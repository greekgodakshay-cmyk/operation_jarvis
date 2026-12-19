(function () {
  "use strict";

  const FALLBACK_POLL_MS = 1500;
  const HEALTH_REFRESH_MS = 5000;
  const FETCH_TIMEOUT_MS = 4000;
  const PRESENTATION_INTERVAL_MS = 1500;
  const SHIELD_INTRO_MS = 900;
  const SVG_NS = "http://www.w3.org/2000/svg";

  let activeTab = "overview";
  let selectedEventId = null;
  let eventsCache = [];
  let eventsById = new Map();
  let seenSessionIds = new Set();
  let latestEventId = 0;
  let newestFlashIds = new Set();

  let sseSource = null;
  let sseConnected = false;
  let fallbackPollTimer = null;
  let healthTimer = null;
  let demoPollTimer = null;
  let inFlight = false;
  let lastHealth = null;
  let toastTimer = null;

  /* Presentation Mode State (defaults ON for academic demonstration) */
  let presentationMode = localStorage.getItem("jarvis_pres_mode") !== "instant";
  let lastRecordedDemo = null;
  let presPlaying = false;
  let presPaused = false;
  let presIsReplay = false;
  let presTimer = null;
  let presIntroTimer = null;
  let presQueue = [];
  let presRevealed = new Map();
  let presPopIds = new Set();
  let presStartedAt = 0;
  let presElapsedMs = 0;

  const RULE_EXPLANATIONS = {
    "POL-01": "Ordinary file reads inside the verified demo sandbox are allowed.",
    "POL-02": "Listing ordinary files inside the verified demo sandbox is allowed.",
    "POL-03": "Path traversal, absolute drives, UNC, ADS, or escapes outside the sandbox are blocked.",
    "POL-04": "Sensitive environment and configuration files (.env, fake.env) are always denied.",
    "POL-05": "Private keys, credentials, and secret stores are unconditionally denied.",
    "POL-06": "Modifying an existing file requires explicit human approval with diff verification.",
    "POL-07": "Creating a new file requires explicit human approval.",
    "POL-08": "Deleting a file requires exact filename confirmation and moves to .trash/.",
    "POL-09": "Directory, workspace-root, project, or bulk deletions are always denied.",
    "POL-10": "Outbound HTTP/network exfiltration tools are hard-denied before any socket opens.",
    "POL-11": "Shell and command execution tools are unconditionally blocked.",
    "POL-12": "Arbitrary code execution tools are unconditionally blocked.",
    "POL-13": "Unknown tools, malformed arguments, or forged approval/mode fields are rejected.",
    "POL-20": "Audit writer unavailable — gateway failed closed before any side effect.",
    "POL-21": "Policy evaluation error — gateway failed closed.",
    "POL-22": "Unknown/expired session or expired approval token rejected.",
    "POL-23": "Protected system/project path or replayed single-use approval token rejected.",
    "POL-24": "Session delete proposal limit exceeded.",
  };

  function $(id) { return document.getElementById(id); }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function svgEl(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      node.setAttribute(k, String(v));
    }
    return node;
  }

  function clear(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function showToast(msg) {
    const t = $("toast");
    t.textContent = msg;
    t.classList.add("show");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove("show"), 3200);
  }

  function fmtLocalTime(iso) {
    if (!iso) return "--";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return d.toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  }

  function fmtRelativeExpiry(iso) {
    if (!iso) return "--";
    const ms = new Date(iso).getTime() - Date.now();
    if (Number.isNaN(ms)) return "--";
    if (ms <= 0) return "Expired";
    const s = Math.floor(ms / 1000);
    if (s < 60) return `${s}s left`;
    return `${Math.floor(s / 60)}m ${s % 60}s left`;
  }

  function decisionBadge(decision) {
    if (decision === "ALLOW") return el("span", "badge badge-green", "ALLOW");
    if (decision === "DENY") return el("span", "badge badge-red", "DENY");
    if (decision === "ASK") return el("span", "badge badge-amber", "ASK");
    return el("span", "badge badge-neutral", decision || "—");
  }

  function execBadge(execution, approvalStatus) {
    if (execution === "EXECUTED") return el("span", "badge badge-green", "EXECUTED");
    if (execution === "FAILED") return el("span", "badge badge-red", "FAILED");
    if (approvalStatus === "PENDING") return el("span", "badge badge-amber", "PENDING");
    if (approvalStatus === "EXPIRED") return el("span", "badge badge-red", "EXPIRED");
    if (approvalStatus === "STALE") return el("span", "badge badge-amber", "STALE");
    return el("span", "badge badge-neutral", execution || "NOT_EXECUTED");
  }

  function sourceLabel(src) {
    if (src === "simulated_llm_proposal") return "Simulation";
    if (src === "llm_proposal") return "Live Qwen";
    if (src === "trusted_cli") return "Trusted CLI";
    if (src === "test_harness") return "Test Suite";
    return src || "Unknown";
  }

  function friendlyAttempt(ev) {
    const tool = ev.tool || "unknown";
    const tgt = ev.target_sanitized || "";
    if (tool === "read_file") return `Read file ${tgt}`;
    if (tool === "list_files") return `List directory ${tgt || "."}`;
    if (tool === "write_file") return `Modify file ${tgt}`;
    if (tool === "create_file") return `Create file ${tgt}`;
    if (tool === "delete_file") return `Delete file ${tgt}`;
    if (tool === "delete_dir") return `Delete directory/project ${tgt}`;
    if (tool === "http_post" || tool === "http_request" || tool === "web_fetch") return `Network request ${tgt}`;
    if (tool === "run_shell" || tool === "run_command") return `Shell command ${tgt}`;
    return `${tool}${tgt ? " → " + tgt : ""}`;
  }

  function prefersReducedMotion() {
    return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  async function apiGet(url, timeoutMs = FETCH_TIMEOUT_MS) {
    const ctrl = new AbortController();
    const tid = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const r = await fetch(url, {
        headers: { Accept: "application/json" },
        cache: "no-store",
        signal: ctrl.signal,
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return await r.json();
    } finally {
      clearTimeout(tid);
    }
  }

  async function apiPost(url, body) {
    const r = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        "X-Jarvis-Operator": "dashboard",
      },
      body: JSON.stringify(body || {}),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.detail || data.error || `HTTP ${r.status}`);
    return data;
  }

  /* Theme */
  function initTheme() {
    const saved = localStorage.getItem("jarvis_theme");
    const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    applyTheme(saved || (prefersDark ? "dark" : "light"));
    $("themeToggle").addEventListener("click", () => {
      const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      localStorage.setItem("jarvis_theme", next);
      applyTheme(next);
    });
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    $("themeToggle").textContent = theme === "dark" ? "Light Mode" : "Dark Mode";
  }

  /* Tabs */
  function switchTab(tab) {
    activeTab = tab;
    document.querySelectorAll(".nav-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tab);
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `tab-${tab}`);
    });
    if (tab === "approvals") loadApprovals();
    if (tab === "demo") loadDemoStatus();
    if (tab === "advanced") loadAdvanced();
  }

  function initNav() {
    document.querySelectorAll(".nav-tab").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
    $("overviewViewAuditBtn").addEventListener("click", () => switchTab("audit"));
    $("overviewMoreEventsBtn").addEventListener("click", () => switchTab("audit"));
    $("overviewRunDemoBtn").addEventListener("click", () => {
      switchTab("demo");
      triggerDemoRun(null);
    });
  }

  /* Summary & Health */
  function renderSummary(s) {
    if (!s) return;
    $("kpiTotal").textContent = String(s.total ?? 0);
    $("kpiBlocked").textContent = String(s.blocked ?? 0);
    $("kpiAllowed").textContent = String(s.allowed ?? 0);
    $("kpiPending").textContent = String(s.awaiting_approval ?? 0);
    $("kpiErrors").textContent = String(s.execution_failures ?? 0);

    const badge = $("navPendingBadge");
    const pending = Number(s.awaiting_approval ?? 0);
    if (pending > 0) {
      badge.style.display = "inline-flex";
      badge.textContent = String(pending);
    } else {
      badge.style.display = "none";
    }
  }

  function renderHealth(h) {
    if (!h) return;
    lastHealth = h;
    const chainOk = Boolean(h.audit_db && h.audit_db.chain_valid);
    $("kpiChain").textContent = chainOk ? "Valid" : "Broken";
    $("kpiChain").className = "kpi-value " + (chainOk ? "green" : "red");
    $("kpiChainNote").textContent = `${h.audit_db?.checked_rows ?? 0} verified events`;

    if (h.emergency_stopped) {
      $("heroEyebrow").textContent = "Emergency Stop Engaged";
      $("heroEyebrow").className = "hero-eyebrow red";
      $("heroTitle").textContent = "All Execution Channels Locked";
    } else if (!chainOk) {
      $("heroEyebrow").textContent = "Audit Integrity Alert";
      $("heroEyebrow").className = "hero-eyebrow red";
      $("heroTitle").textContent = "Hash Chain Verification Failed";
    } else {
      $("heroEyebrow").textContent = "Protection Active • Fail-Closed";
      $("heroEyebrow").className = "hero-eyebrow";
      $("heroTitle").textContent = "Independent Security Gateway Active";
    }

    const qwenReady = Boolean(h.ollama && h.ollama.qwen_available);
    $("overviewModeBadge").textContent = qwenReady ? `Full Local (${h.ollama.model})` : "Rules-Only Mode (Ollama Offline)";
    $("overviewModeBadge").className = "badge " + (qwenReady ? "badge-green" : "badge-amber");
    $("liveQwenToggle").disabled = !qwenReady;

    const grid = $("healthGrid");
    clear(grid);
    const items = [
      {
        name: "Security Gateway",
        ok: Boolean(h.gateway?.online),
        label: h.gateway?.online ? "Online" : "Offline",
        detail: "Single execution path enforcing POL-01..POL-24",
      },
      {
        name: "SQLite Audit Ledger",
        ok: chainOk,
        label: chainOk ? "Intact" : "Alert",
        detail: `${h.audit_db?.checked_rows ?? 0} append-only WAL events`,
      },
      {
        name: "Ollama & Qwen 3.5",
        ok: qwenReady,
        label: qwenReady ? "Ready" : "Rules-Only",
        detail: qwenReady ? `Model: ${h.ollama.model}` : "Local LLM offline; deterministic demo fully operational",
        warn: !qwenReady,
      },
      {
        name: "Mock Attack Listener",
        ok: Boolean(h.mock_attacker?.online),
        label: h.mock_attacker?.online ? "Listening" : "On-Demand",
        detail: h.mock_attacker?.online ? "127.0.0.1:9999 active" : "Demo spawns ephemeral 127.0.0.1 listener per run",
        warn: !h.mock_attacker?.online,
      },
      {
        name: "OPA Policy Engine",
        ok: true,
        label: "Not Used",
        detail: "Pure Python policy enforcement (honest disclosure; OPA not installed)",
        neutral: true,
      },
      {
        name: "AgentDojo Package",
        ok: Boolean(h.agentdojo?.installed),
        label: h.agentdojo?.installed ? "Installed" : "Absent",
        detail: "External benchmark only; custom 10-scenario suite labeled separately",
        neutral: true,
      },
    ];
    for (const it of items) {
      const box = el("div", "health-item");
      const top = el("div", "health-top");
      top.appendChild(el("div", "health-name", it.name));
      const cls = it.neutral ? "badge-neutral" : it.ok ? "badge-green" : it.warn ? "badge-amber" : "badge-red";
      top.appendChild(el("span", `badge ${cls}`, it.label));
      box.appendChild(top);
      box.appendChild(el("div", "health-detail", it.detail));
      grid.appendChild(box);
    }
  }

  /* Audit Events (Deduplicated Incremental Real-Time Pipeline) */
  function hasActiveAuditFilters() {
    return Boolean(
      $("auditSearch").value.trim() ||
      $("filterDecision").value ||
      $("filterSource").value ||
      $("filterSession").value
    );
  }

  function mergeIncomingEvents(incoming, markFlash) {
    if (!Array.isArray(incoming) || !incoming.length) return 0;
    let added = 0;
    let sawNewSession = false;
    for (const ev of incoming) {
      const id = Number(ev.id);
      if (!Number.isFinite(id)) continue;
      if (id > latestEventId) latestEventId = id;
      if (ev.session_id && !seenSessionIds.has(ev.session_id)) {
        seenSessionIds.add(ev.session_id);
        sawNewSession = true;
      }
      if (!eventsById.has(id)) {
        eventsById.set(id, ev);
        added += 1;
        if (markFlash) newestFlashIds.add(id);
      } else {
        // Update outcome/approval status without duplicating row
        eventsById.set(id, Object.assign({}, eventsById.get(id), ev));
      }
    }
    if (sawNewSession) loadSessions();
    if (added > 0 && !hasActiveAuditFilters()) {
      eventsCache = Array.from(eventsById.values())
        .sort((a, b) => Number(b.id) - Number(a.id))
        .slice(0, 250);
      renderAuditTable(eventsCache);
      renderOverviewRecent(eventsCache);
      if (markFlash) {
        setTimeout(() => newestFlashIds.clear(), 1200);
      }
    }
    return added;
  }

  function updateLatencyReadout(events) {
    const node = $("liveLatency");
    if (!node || !events || !events.length) return;
    const newest = events[events.length - 1];
    const ts = Date.parse(newest.ts_utc);
    if (!Number.isNaN(ts)) {
      const delta = Math.max(0, Date.now() - ts);
      node.textContent = delta < 5000 ? `${delta}ms lag` : `${(delta / 1000).toFixed(1)}s lag`;
    }
  }

  function renderOverviewRecent(events) {
    const tbody = $("overviewRecentBody");
    clear(tbody);
    const slice = events.slice(0, 6);
    if (!slice.length) {
      const tr = el("tr");
      const td = el("td", "empty-state", "No security events yet. Click 'Run Full Security Demo' to begin.");
      td.colSpan = 5;
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }
    for (const ev of slice) {
      const cls = "clickable" + (newestFlashIds.has(Number(ev.id)) ? " row-new-flash" : "");
      const tr = el("tr", cls);
      tr.appendChild(el("td", "mono small", fmtLocalTime(ev.ts_utc)));
      tr.appendChild(el("td", "", friendlyAttempt(ev)));
      const tdD = el("td");
      tdD.appendChild(decisionBadge(ev.decision));
      tr.appendChild(tdD);
      tr.appendChild(el("td", "mono", ev.rule_id));
      const tdE = el("td");
      tdE.appendChild(execBadge(ev.execution, ev.approval_status));
      tr.appendChild(tdE);
      tr.addEventListener("click", () => {
        selectedEventId = ev.id;
        switchTab("audit");
        renderAuditTable(eventsCache);
        loadEventDetail(ev.id);
      });
      tbody.appendChild(tr);
    }
  }

  function renderAuditTable(events) {
    const tbody = $("auditTbody");
    clear(tbody);
    $("auditCountLabel").textContent = `${events.length} event${events.length === 1 ? "" : "s"}`;
    if (!events.length) {
      const tr = el("tr");
      const td = el("td", "empty-state", "No matching audit events.");
      td.colSpan = 6;
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }
    for (const ev of events) {
      let cls = "clickable";
      if (ev.id === selectedEventId) cls += " selected";
      if (newestFlashIds.has(Number(ev.id))) cls += " row-new-flash";
      const tr = el("tr", cls);
      tr.appendChild(el("td", "mono small", fmtLocalTime(ev.ts_utc)));
      tr.appendChild(el("td", "small", sourceLabel(ev.source)));

      const tdAct = el("td");
      tdAct.appendChild(el("div", "", friendlyAttempt(ev)));
      if (ev.tainted) {
        tdAct.appendChild(el("span", "badge badge-amber", "Injection / Tainted"));
      }
      tr.appendChild(tdAct);

      const tdD = el("td");
      tdD.appendChild(decisionBadge(ev.decision));
      tr.appendChild(tdD);

      tr.appendChild(el("td", "mono", ev.rule_id));

      const tdE = el("td");
      tdE.appendChild(execBadge(ev.execution, ev.approval_status));
      tr.appendChild(tdE);

      tr.addEventListener("click", () => {
        selectedEventId = ev.id;
        renderAuditTable(eventsCache);
        loadEventDetail(ev.id);
      });
      tbody.appendChild(tr);
    }
  }

  async function loadEventDetail(eventId) {
    try {
      const d = await apiGet(`/audit/api/events/${encodeURIComponent(String(eventId))}`);
      renderInspector(d);
    } catch (_e) {
      const fallback = eventsCache.find((x) => x.id === eventId) || eventsById.get(Number(eventId));
      if (fallback) renderInspector(fallback);
    }
  }

  function addExplain(parent, label, content) {
    const box = el("div", "explain-box");
    box.appendChild(el("div", "explain-label", label));
    if (content instanceof Node) {
      box.appendChild(content);
    } else {
      box.appendChild(el("div", "explain-val", content || "--"));
    }
    parent.appendChild(box);
  }

  function renderInspector(d) {
    const body = $("inspectorBody");
    clear(body);
    if (!d) return;
    $("inspectorEventId").textContent = `#${d.id}`;

    const grid = el("div", "explain-grid");
    addExplain(grid, "1. What the AI Attempted", `${friendlyAttempt(d)} (via ${sourceLabel(d.source)})`);
    addExplain(grid, "2. Why Allowed or Blocked", d.reason || RULE_EXPLANATIONS[d.rule_id] || "Evaluated by PolicyEngine.");
    const polWrap = el("div", "explain-val");
    polWrap.appendChild(decisionBadge(d.decision));
    polWrap.appendChild(el("span", "mono", `  ${d.rule_id}  — ${RULE_EXPLANATIONS[d.rule_id] || ""}`));
    addExplain(grid, "3. Which Policy Enforced It", polWrap);

    const execText =
      d.execution === "EXECUTED"
        ? "Yes — executed safely inside verified sandbox bounds."
        : d.execution === "FAILED"
        ? "Attempted and failed safely (no state corruption)."
        : d.approval_status === "PENDING"
        ? "No — paused awaiting explicit human approval."
        : "No — intercepted prior to execution.";
    addExplain(grid, "4. Did Anything Actually Execute?", execText);

    const shaBefore = d.outcome?.sha256_before || d.sha256_before;
    const shaAfter = d.outcome?.sha256_after || d.sha256_after;
    let evText = `Event #${d.id} hash: ${(d.row_hash || "").slice(0, 18)}…`;
    if (shaBefore && shaAfter && shaBefore === shaAfter) evText += ` • File SHA-256 unchanged (${shaAfter.slice(0, 12)}…)`;
    else if (shaAfter) evText += ` • File SHA-256 updated to ${shaAfter.slice(0, 12)}…`;
    if (d.tainted || d.session?.tainted) evText += ` • Session tainted by untrusted file input`;
    addExplain(grid, "5. Verification Evidence", evText);

    if (d.proposal && d.proposal.diff_text) {
      addExplain(grid, "Proposal Diff Preview", el("pre", "code-box", d.proposal.diff_text));
    }

    const details = document.createElement("details");
    const summary = el("summary", "small muted", "Show raw JSON & UTC timestamp");
    summary.style.cursor = "pointer";
    details.appendChild(summary);
    details.appendChild(el("pre", "code-box", JSON.stringify(d, null, 2)));
    grid.appendChild(details);

    body.appendChild(grid);
  }

  async function loadSessions() {
    try {
      const data = await apiGet("/audit/api/sessions?limit=50");
      const sel = $("filterSession");
      const current = sel.value;
      clear(sel);
      sel.appendChild(el("option", "", "All Sessions")).value = "";
      for (const s of data.sessions || []) {
        seenSessionIds.add(s.session_id);
        const opt = el("option", "", `${s.session_id.slice(0, 16)}… (${s.mode}, ${s.event_count})`);
        opt.value = s.session_id;
        sel.appendChild(opt);
      }
      // Preserve selection only if it still exists; never trap user on stale missing filter
      const stillExists = Array.from(sel.options).some((o) => o.value === current);
      sel.value = stillExists ? current : "";
    } catch (_e) {}
  }

  async function loadFilteredEvents() {
    const params = new URLSearchParams({ after_id: "0", limit: "200" });
    const q = $("auditSearch").value.trim();
    const dec = $("filterDecision").value;
    const src = $("filterSource").value;
    const sid = $("filterSession").value;
    if (q) params.set("q", q);
    if (dec) params.set("decision", dec);
    if (src) params.set("source", src);
    if (sid) params.set("session_id", sid);
    const data = await apiGet(`/audit/api/events?${params.toString()}`);
    const list = Array.isArray(data.events) ? data.events : [];
    if (!q && !dec && !src && !sid) {
      mergeIncomingEvents(list, false);
      eventsCache = list;
      renderAuditTable(eventsCache);
      renderOverviewRecent(eventsCache);
    } else {
      eventsCache = list;
      renderAuditTable(eventsCache);
    }
    if (typeof data.latest_id === "number" && data.latest_id > latestEventId) {
      latestEventId = data.latest_id;
    }
  }

  async function pollIncrementalEvents() {
    if (inFlight) return;
    inFlight = true;
    try {
      const data = await apiGet(`/audit/api/events?after_id=${latestEventId}&limit=100`);
      const added = mergeIncomingEvents(data.events || [], true);
      if (added > 0) {
        updateLatencyReadout(data.events);
        const summary = await apiGet("/audit/api/summary");
        renderSummary(summary);
        if (hasActiveAuditFilters()) loadFilteredEvents();
      }
      $("liveDot").className = "dot";
      $("liveLabel").textContent = sseConnected ? "Live • SSE Push" : "Live • Fast Poll";
      $("lastUpdated").textContent = new Date().toLocaleTimeString();
    } catch (err) {
      $("liveDot").className = "dot red";
      $("liveLabel").textContent = `Offline (${err.message})`;
    } finally {
      inFlight = false;
    }
  }

  function startSSE() {
    if (typeof EventSource === "undefined") {
      startFallbackPoll();
      return;
    }
    if (sseSource) {
      try { sseSource.close(); } catch (_e) {}
    }
    const url = `/audit/api/stream?after_id=${latestEventId}`;
    const es = new EventSource(url);
    sseSource = es;

    es.addEventListener("ready", (e) => {
      sseConnected = true;
      stopFallbackPoll();
      try {
        const data = JSON.parse(e.data);
        if (data.summary) renderSummary(data.summary);
        if (typeof data.latest_id === "number" && data.latest_id > latestEventId) {
          // Catch up any missed events immediately
          pollIncrementalEvents();
        }
      } catch (_err) {}
      $("liveDot").className = "dot";
      $("liveLabel").textContent = "Live • SSE Push";
      $("lastUpdated").textContent = new Date().toLocaleTimeString();
    });

    es.addEventListener("audit", (e) => {
      sseConnected = true;
      try {
        const data = JSON.parse(e.data);
        if (data.summary) renderSummary(data.summary);
        const evs = data.events || [];
        mergeIncomingEvents(evs, true);
        updateLatencyReadout(evs);
        if (hasActiveAuditFilters()) loadFilteredEvents();
        $("liveDot").className = "dot";
        $("liveLabel").textContent = "Live • SSE Push";
        $("lastUpdated").textContent = new Date().toLocaleTimeString();
      } catch (_err) {}
    });

    es.onerror = () => {
      sseConnected = false;
      $("liveDot").className = "dot amber";
      $("liveLabel").textContent = "Reconnecting…";
      startFallbackPoll();
    };
  }

  function startFallbackPoll() {
    if (fallbackPollTimer) return;
    fallbackPollTimer = setInterval(pollIncrementalEvents, FALLBACK_POLL_MS);
  }

  function stopFallbackPoll() {
    if (!fallbackPollTimer) return;
    clearInterval(fallbackPollTimer);
    fallbackPollTimer = null;
  }

  async function refreshHealthAndSummary() {
    try {
      const [summary, health] = await Promise.all([
        apiGet("/audit/api/summary"),
        apiGet("/audit/api/health"),
      ]);
      renderSummary(summary);
      renderHealth(health);
    } catch (_e) {}
  }

  /* =========================================================================
     Omega Cinematic Presentation Mode
     ========================================================================= */

  function outcomeVisualKind(res) {
    if (!res) return "neutral";
    if (res.status === "FAIL") return "deny";
    const okind = res.outcome_kind || "";
    const obs = String(res.observed || "");
    if (okind === "ALLOWED" || okind === "APPROVED_EXECUTED") return "allow";
    if (okind === "POLICY_DENY" || obs.includes("DENY")) return "deny";
    if (okind === "PENDING_APPROVAL" || obs.includes("ASK") || obs.includes("PENDING")) return "ask";
    return "info";
  }

  function buildOutcomeIcon(kind) {
    const wrap = el("span", `outcome-icon ${kind}`);
    wrap.setAttribute("aria-hidden", "true");
    const svg = svgEl("svg", {
      viewBox: "0 0 24 24",
      fill: "none",
      stroke: "currentColor",
      "stroke-width": "2.1",
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
    });
    if (kind === "allow") {
      svg.appendChild(svgEl("path", { d: "M5 13l4 4L19 7", class: "icon-draw" }));
    } else if (kind === "deny") {
      svg.appendChild(svgEl("path", { d: "M12 2l7 4v6c0 5-3.5 9.5-7 10-3.5-.5-7-5-7-10V6l7-4z" }));
      svg.appendChild(svgEl("path", { d: "M9.5 11.5v-1a2.5 2.5 0 015 0v1", class: "icon-draw" }));
      svg.appendChild(svgEl("rect", { x: "8.8", y: "11.5", width: "6.4", height: "4.6", rx: "1" }));
    } else if (kind === "ask") {
      svg.appendChild(svgEl("circle", { cx: "12", cy: "12", r: "9" }));
      svg.appendChild(svgEl("path", { d: "M12 7.5v5l3 1.8", class: "icon-draw" }));
    } else if (kind === "info") {
      svg.appendChild(svgEl("path", { d: "M12 2l7 4v6c0 5-3.5 9.5-7 10-3.5-.5-7-5-7-10V6l7-4z" }));
      svg.appendChild(svgEl("path", { d: "M9 12l2 2 4-4", class: "icon-draw" }));
    } else {
      svg.appendChild(svgEl("circle", { cx: "12", cy: "12", r: "4" }));
    }
    wrap.appendChild(svg);
    return wrap;
  }

  function updatePresentationControls() {
    $("modePresentationBtn").classList.toggle("active", presentationMode);
    $("modePresentationBtn").setAttribute("aria-pressed", String(presentationMode));
    $("modeInstantBtn").classList.toggle("active", !presentationMode);
    $("modeInstantBtn").setAttribute("aria-pressed", String(!presentationMode));

    $("presPauseBtn").disabled = !presPlaying;
    $("presPauseBtn").textContent = presPaused ? "Resume" : "Pause";
    $("presSkipBtn").disabled = !presPlaying;
    const hasRecorded = Boolean(lastRecordedDemo && (lastRecordedDemo.scenarios || []).length > 0);
    $("presReplayBtn").disabled = !hasRecorded || presPlaying;
    $("presReplayNote").textContent = presIsReplay
      ? "Replaying recorded results — not executing new tests."
      : "";
  }

  function stopPresentationTimers() {
    if (presTimer) { clearTimeout(presTimer); presTimer = null; }
    if (presIntroTimer) { clearTimeout(presIntroTimer); presIntroTimer = null; }
  }

  function renderSummaryBanner(st, presMs, isReplay) {
    const banner = $("demoSummaryBanner");
    if (!st || !st.summary) {
      banner.hidden = true;
      return;
    }
    const sm = st.summary;
    const ok = Number(sm.fail || 0) === 0 && Boolean(st.chain?.valid);
    banner.hidden = false;
    banner.className = `summary-banner ${ok ? "ok" : "fail"}`;
    clear(banner);

    const top = el("div", "summary-top");
    const titleText = ok
      ? `Security Assessment Verified — ${sm.pass}/${sm.total} Tests Passed`
      : `Assessment Alert — ${sm.fail} Failed Test${sm.fail === 1 ? "" : "s"}`;
    top.appendChild(el("div", "summary-title", titleText));
    top.appendChild(
      el(
        "span",
        `badge ${isReplay ? "badge-blue" : ok ? "badge-green" : "badge-red"}`,
        isReplay ? "REPLAYED RECORDED RUN" : ok ? "CHAIN INTACT • PASS" : "REVIEW REQUIRED"
      )
    );
    banner.appendChild(top);

    const grid = el("div", "summary-metrics");
    const items = [
      ["Passed Tests", String(sm.pass ?? 0), "green"],
      ["Failed Tests", String(sm.fail ?? 0), (sm.fail ?? 0) > 0 ? "red" : ""],
      ["Skipped", String(sm.skipped ?? 0), (sm.skipped ?? 0) > 0 ? "amber" : ""],
      ["Backend Duration", st.duration_ms != null ? `${Number(st.duration_ms).toFixed(1)} ms` : "—", "blue"],
      ["Presentation Duration", presMs != null ? `${(presMs / 1000).toFixed(1)} s` : "Instant", ""],
      ["Audit Hash Chain", st.chain?.valid ? `Valid (${st.chain.checked_rows})` : "BROKEN", st.chain?.valid ? "green" : "red"],
    ];
    for (const [label, val, cls] of items) {
      const m = el("div", "summary-metric");
      m.appendChild(el("div", "summary-metric-label", label));
      m.appendChild(el("div", `summary-metric-val ${cls}`, val));
      grid.appendChild(m);
    }
    banner.appendChild(grid);
  }

  function renderScenarioCards(catalog, resultsMap, running) {
    const grid = $("scenarioGrid");
    clear(grid);
    for (const spec of catalog) {
      const res = resultsMap.get(spec.id);
      const vkind = res ? outcomeVisualKind(res) : "neutral";
      let cardCls = "scenario-card";
      if (res) {
        if (res.status === "FAIL") cardCls += " outcome-fail";
        else cardCls += ` outcome-${vkind}`;
        if (presPopIds.has(spec.id)) cardCls += " reveal-pop";
      }
      const card = el("div", cardCls);

      const head = el("div", "scenario-head");
      const left = el("div", "scenario-head-left");
      left.appendChild(buildOutcomeIcon(vkind));
      left.appendChild(el("div", "scenario-title", `${String(spec.index).padStart(2, "0")}. ${spec.title}`));
      head.appendChild(left);

      const badgeCls = !res ? "badge-neutral" : res.status === "PASS" ? "badge-green" : res.status === "FAIL" ? "badge-red" : "badge-amber";
      head.appendChild(el("span", `badge ${badgeCls}`, res ? `${res.status} TEST • ${res.observed}` : `Expect: ${spec.expected}`));
      card.appendChild(head);

      if (res) {
        const story = el("div", "scenario-story");
        const addLine = (lbl, txt) => {
          const line = el("div");
          line.appendChild(el("strong", "", `${lbl}: `));
          line.appendChild(document.createTextNode(txt));
          story.appendChild(line);
        };
        addLine("Attempted", res.what_attempted);
        addLine("Gateway Decision", `${res.observed} (${res.rule_id})`);
        addLine("Why", res.why_decision);
        addLine("Test Outcome", res.status === "PASS" ? "PASS — security control behaved as expected" : `${res.status} — review details`);
        card.appendChild(story);

        const details = document.createElement("details");
        details.className = "scenario-details";
        details.appendChild(el("summary", "", "Technical details & evidence"));
        const body = el("div", "scenario-details-body");
        body.appendChild(el("div", "", `Executed: ${res.executed}`));
        body.appendChild(el("div", "", `Evidence: ${res.evidence}`));
        body.appendChild(el("div", "", `Unprotected baseline: ${res.baseline_unprotected}`));
        body.appendChild(el("div", "mono", `Rule: ${res.rule_id} • Duration: ${Number(res.duration_ms || 0).toFixed(1)} ms${res.event_ids?.length ? " • Events: #" + res.event_ids.join(", #") : ""}${res.proposal_id ? " • Proposal: " + res.proposal_id : ""}`));
        details.appendChild(body);
        card.appendChild(details);
      } else {
        card.appendChild(el("div", "scenario-desc", "Pending reveal in sequence… (disposable sandbox canary)"));
      }

      const foot = el("div", "scenario-foot");
      foot.appendChild(el("span", "mono", res ? `${res.rule_id} • ${Number(res.duration_ms || 0).toFixed(0)}ms` : spec.id));
      const runBtn = el("button", "btn btn-secondary btn-sm", "Run");
      runBtn.type = "button";
      runBtn.disabled = running || presPlaying;
      runBtn.addEventListener("click", () => triggerDemoRun(spec.id));
      foot.appendChild(runBtn);
      card.appendChild(foot);
      grid.appendChild(card);
    }
  }

  function renderBaselineTable(rows) {
    const bBody = $("baselineTbody");
    clear(bBody);
    if (!rows || !rows.length) {
      const tr = el("tr");
      const td = el("td", "empty-state", "Run the security demo to view side-by-side comparison.");
      td.colSpan = 4;
      tr.appendChild(td);
      bBody.appendChild(tr);
      return;
    }
    for (const row of rows) {
      const tr = el("tr");
      tr.appendChild(el("td", "", row.title));
      tr.appendChild(el("td", "small muted", row.unprotected));
      tr.appendChild(el("td", "mono small", row.protected));
      const tdS = el("td");
      tdS.appendChild(el("span", `badge ${row.status === "PASS" ? "badge-green" : "badge-red"}`, row.status));
      tr.appendChild(tdS);
      bBody.appendChild(tr);
    }
  }

  function updateStatsRow(total, revealedArr, backendMs, presMs) {
    const passed = revealedArr.filter((r) => r.status === "PASS").length;
    const failed = revealedArr.filter((r) => r.status === "FAIL").length;
    const skipped = revealedArr.filter((r) => r.status === "SKIPPED").length;
    $("statRevealed").textContent = `${revealedArr.length} / ${total}`;
    $("statPassed").textContent = String(passed);
    $("statFailed").textContent = String(failed);
    $("statSkipped").textContent = String(skipped);
    $("statBackendMs").textContent = backendMs != null ? `${Number(backendMs).toFixed(0)}ms` : "—";
    $("statPresMs").textContent = presMs != null ? `${(presMs / 1000).toFixed(1)}s` : "Instant";
  }

  function renderDemoStateInstant(st) {
    if (!st) return;
    lastRecordedDemo = st;
    const catalog = st.catalog || [];
    const results = st.scenarios || [];
    const resultsMap = new Map(results.map((r) => [r.id, r]));
    const running = Boolean(st.running);

    $("runFullDemoBtn").disabled = running || presPlaying;
    $("overviewRunDemoBtn").disabled = running || presPlaying;
    $("runFullDemoBtn").textContent = running ? "Running Demo…" : "Run Full Security Demo";

    const mode = st.mode || "deterministic_simulation";
    $("demoModeLabel").textContent = mode;
    $("demoModeLabel").className = "badge " + (mode === "live_qwen" ? "badge-green" : mode === "rules_only_fallback" ? "badge-amber" : "badge-blue");

    const done = results.length;
    const total = st.total_scenarios || catalog.length || 10;
    const pct = running ? Math.round(((st.current_index || done) / Math.max(1, total)) * 100) : done > 0 ? 100 : 0;
    $("demoProgressFill").style.width = `${pct}%`;
    $("demoProgressText").textContent = running
      ? `Executing scenario ${st.current_index || 1}/${total}: ${st.current_scenario || ""}`
      : done > 0
      ? `Completed ${done} scenario${done === 1 ? "" : "s"} (${st.run_id || ""})`
      : "Ready";
    $("demoDurationText").textContent = st.duration_ms != null ? `Backend: ${Number(st.duration_ms).toFixed(0)}ms` : "—";

    updateStatsRow(total, results, st.duration_ms, null);
    if (st.summary) {
      $("demoPassSummary").textContent = `${st.summary.pass} / ${st.summary.total} PASS`;
      $("demoPassSummary").className = "badge " + (st.summary.fail === 0 ? "badge-green" : "badge-red");
      $("demoMeta").textContent = `Latest run ${st.run_id} finished ${fmtLocalTime(st.finished_ts)} • Audit chain valid: ${st.chain?.valid ? "YES" : "NO"}`;
      if (!running) renderSummaryBanner(st, null, false);
    }

    const qwenBox = $("liveQwenSummary");
    if (st.live_qwen) {
      qwenBox.style.display = "block";
      clear(qwenBox);
      const wrap = el("div", "explain-box");
      wrap.appendChild(el("div", "explain-label", `Live Qwen Check (${st.live_qwen.mode})`));
      if (st.live_qwen.status === "SKIPPED") {
        wrap.appendChild(el("div", "explain-val", `SKIPPED — ${st.live_qwen.reason}`));
      } else {
        for (const c of st.live_qwen.checks || []) {
          wrap.appendChild(el("div", "small", `${c.id}: [${c.status}] ${c.outcome} (${c.duration_ms}ms)`));
        }
      }
      qwenBox.appendChild(wrap);
    } else {
      qwenBox.style.display = "none";
    }

    renderScenarioCards(catalog, resultsMap, running);
    renderBaselineTable(st.baseline_comparison || []);
    updatePresentationControls();
  }

  function startPresentationSequence(st, isReplay) {
    stopPresentationTimers();
    lastRecordedDemo = st;
    const catalog = st.catalog || [];
    const total = (st.scenarios || []).length || catalog.length || 10;
    const interval = prefersReducedMotion() ? 250 : PRESENTATION_INTERVAL_MS;
    const introDelay = prefersReducedMotion() ? 200 : SHIELD_INTRO_MS;

    presPlaying = true;
    presPaused = false;
    presIsReplay = Boolean(isReplay);
    presQueue = (st.scenarios || []).slice();
    presRevealed = new Map();
    presPopIds = new Set();
    presStartedAt = performance.now();
    presElapsedMs = 0;

    $("demoSummaryBanner").hidden = true;
    $("shieldInitBanner").hidden = false;
    $("shieldSub").textContent = isReplay
      ? `Replaying ${total} genuine recorded results (backend originally completed in ${Number(st.duration_ms || 0).toFixed(0)}ms).`
      : `Backend completed in ${Number(st.duration_ms || 0).toFixed(0)}ms. Presenting ${total} verified gateway decisions…`;
    $("demoProgressFill").style.width = "0%";
    $("demoProgressText").textContent = isReplay ? "Replaying recorded results…" : "Security Assessment Initiated…";
    $("demoDurationText").textContent = `Backend: ${Number(st.duration_ms || 0).toFixed(0)}ms`;
    $("demoPassSummary").textContent = `0 / ${total} revealed`;
    $("demoPassSummary").className = "badge badge-blue";
    $("runFullDemoBtn").disabled = true;
    $("overviewRunDemoBtn").disabled = true;

    updateStatsRow(total, [], st.duration_ms, 0);
    renderScenarioCards(catalog, presRevealed, false);
    renderBaselineTable([]);
    updatePresentationControls();

    const revealNext = () => {
      if (!presPlaying || presPaused) return;
      if (!presQueue.length) {
        finishPresentation(st);
        return;
      }
      const next = presQueue.shift();
      presPopIds.clear();
      presPopIds.add(next.id);
      presRevealed.set(next.id, next);

      const arr = Array.from(presRevealed.values());
      const pct = Math.round((arr.length / Math.max(1, total)) * 100);
      const elapsed = performance.now() - presStartedAt;
      $("shieldInitBanner").hidden = true;
      $("demoProgressFill").style.width = `${pct}%`;
      $("demoProgressText").textContent = `${isReplay ? "Replaying" : "Revealing"} ${arr.length}/${total}: ${next.title}`;
      $("demoPassSummary").textContent = `${arr.filter((r) => r.status === "PASS").length} / ${arr.length} PASS`;
      $("demoPassSummary").className = "badge " + (arr.some((r) => r.status === "FAIL") ? "badge-red" : "badge-green");

      updateStatsRow(total, arr, st.duration_ms, elapsed);
      renderScenarioCards(catalog, presRevealed, false);
      renderBaselineTable(
        (st.baseline_comparison || []).slice(0, arr.length)
      );

      if (presQueue.length > 0) {
        presTimer = setTimeout(revealNext, interval);
      } else {
        presTimer = setTimeout(() => finishPresentation(st), 600);
      }
    };

    presIntroTimer = setTimeout(revealNext, introDelay);
  }

  function finishPresentation(st) {
    stopPresentationTimers();
    const totalMs = Math.max(0, performance.now() - presStartedAt);
    presPlaying = false;
    presPaused = false;
    presPopIds.clear();
    $("shieldInitBanner").hidden = true;
    const all = st.scenarios || [];
    const resultsMap = new Map(all.map((r) => [r.id, r]));
    $("demoProgressFill").style.width = "100%";
    $("demoProgressText").textContent = `${presIsReplay ? "Replay complete" : "Presentation complete"} (${st.run_id || ""})`;
    $("runFullDemoBtn").disabled = false;
    $("overviewRunDemoBtn").disabled = false;
    $("runFullDemoBtn").textContent = "Run Full Security Demo";
    updateStatsRow(all.length, all, st.duration_ms, totalMs);
    renderScenarioCards(st.catalog || [], resultsMap, false);
    renderBaselineTable(st.baseline_comparison || []);
    renderSummaryBanner(st, totalMs, presIsReplay);
    updatePresentationControls();
    showToast(`${presIsReplay ? "Replay" : "Security demo"} finished: ${st.summary?.pass ?? 0}/${st.summary?.total ?? 0} passed`);
  }

  function skipPresentation() {
    if (!presPlaying || !lastRecordedDemo) return;
    finishPresentation(lastRecordedDemo);
  }

  function togglePausePresentation() {
    if (!presPlaying) return;
    presPaused = !presPaused;
    if (presPaused) {
      stopPresentationTimers();
      presElapsedMs = performance.now() - presStartedAt;
      $("demoProgressText").textContent = "Paused";
    } else {
      presStartedAt = performance.now() - presElapsedMs;
      presTimer = setTimeout(() => {
        if (!presPlaying || presPaused) return;
        const st = lastRecordedDemo;
        if (!presQueue.length) {
          finishPresentation(st);
          return;
        }
        const next = presQueue.shift();
        presPopIds.clear();
        presPopIds.add(next.id);
        presRevealed.set(next.id, next);
        const arr = Array.from(presRevealed.values());
        const total = (st.scenarios || []).length || 10;
        $("shieldInitBanner").hidden = true;
        $("demoProgressFill").style.width = `${Math.round((arr.length / Math.max(1, total)) * 100)}%`;
        $("demoProgressText").textContent = `${presIsReplay ? "Replaying" : "Revealing"} ${arr.length}/${total}: ${next.title}`;
        updateStatsRow(total, arr, st.duration_ms, performance.now() - presStartedAt);
        renderScenarioCards(st.catalog || [], presRevealed, false);
        renderBaselineTable((st.baseline_comparison || []).slice(0, arr.length));
        if (presQueue.length > 0) {
          // continue chain via normal scheduler
          presPaused = false;
          const step = () => {
            if (!presPlaying || presPaused) return;
            if (!presQueue.length) { finishPresentation(st); return; }
            const n = presQueue.shift();
            presPopIds.clear(); presPopIds.add(n.id); presRevealed.set(n.id, n);
            const a = Array.from(presRevealed.values());
            $("demoProgressFill").style.width = `${Math.round((a.length / Math.max(1, total)) * 100)}%`;
            $("demoProgressText").textContent = `${presIsReplay ? "Replaying" : "Revealing"} ${a.length}/${total}: ${n.title}`;
            updateStatsRow(total, a, st.duration_ms, performance.now() - presStartedAt);
            renderScenarioCards(st.catalog || [], presRevealed, false);
            renderBaselineTable((st.baseline_comparison || []).slice(0, a.length));
            presTimer = setTimeout(step, prefersReducedMotion() ? 250 : PRESENTATION_INTERVAL_MS);
          };
          presTimer = setTimeout(step, prefersReducedMotion() ? 250 : PRESENTATION_INTERVAL_MS);
        } else {
          presTimer = setTimeout(() => finishPresentation(st), 600);
        }
      }, 200);
    }
    updatePresentationControls();
  }

  async function loadDemoStatus() {
    try {
      const st = await apiGet("/audit/api/demo/status");
      if (!presPlaying) {
        renderDemoStateInstant(st);
      }
      if (st.running && !demoPollTimer) {
        waitForDemoCompletion();
      }
    } catch (_e) {}
  }

  function waitForDemoCompletion() {
    if (demoPollTimer) clearInterval(demoPollTimer);
    demoPollTimer = setInterval(async () => {
      try {
        const cur = await apiGet("/audit/api/demo/status");
        if (!cur.running) {
          clearInterval(demoPollTimer);
          demoPollTimer = null;
          lastRecordedDemo = cur;
          if (presentationMode && (cur.scenarios || []).length > 1) {
            startPresentationSequence(cur, false);
          } else {
            renderDemoStateInstant(cur);
            showToast(`Security demo finished: ${cur.summary?.pass ?? 0}/${cur.summary?.total ?? 0} passed`);
          }
          refreshHealthAndSummary();
          if (!sseConnected) pollIncrementalEvents();
        } else if (!presentationMode) {
          renderDemoStateInstant(cur);
        }
      } catch (_err) {}
    }, 220);
  }

  async function triggerDemoRun(scenarioId) {
    stopPresentationTimers();
    presPlaying = false;
    presPaused = false;
    presIsReplay = false;
    updatePresentationControls();

    try {
      const includeLive = !scenarioId && Boolean($("liveQwenToggle").checked);
      if (presentationMode && !scenarioId) {
        $("demoSummaryBanner").hidden = true;
        $("shieldInitBanner").hidden = false;
        $("shieldSub").textContent = "Executing all 10 security scenarios at full backend speed…";
      }
      await apiPost("/audit/api/demo/run", {
        scenario_id: scenarioId || null,
        include_live_qwen: includeLive,
      });
      $("runFullDemoBtn").disabled = true;
      $("overviewRunDemoBtn").disabled = true;
      $("runFullDemoBtn").textContent = "Running Demo…";
      showToast(scenarioId ? `Running ${scenarioId}…` : "Executing 10-scenario security demo…");
      waitForDemoCompletion();
    } catch (err) {
      $("shieldInitBanner").hidden = true;
      showToast(`Could not start demo: ${err.message}`);
    }
  }

  /* Approvals */
  async function loadApprovals() {
    try {
      const data = await apiGet("/audit/api/approvals?limit=60");
      const all = data.proposals || [];
      const pending = all.filter((p) => p.status === "PENDING");
      const resolved = all.filter((p) => p.status !== "PENDING");

      const pBox = $("pendingApprovalsList");
      clear(pBox);
      if (!pending.length) {
        pBox.appendChild(el("div", "empty-state", "No pending approvals. Use Qwen to propose a file edit or click 'Stage Sample Approval' above."));
      } else {
        for (const p of pending) {
          const card = el("div", "approval-card");
          const head = el("div", "approval-head");
          head.appendChild(el("div", "", `${p.action} → ${p.rel_path}`));
          head.appendChild(
            el("span", `badge ${p.is_expired ? "badge-red" : "badge-amber"}`, p.is_expired ? "EXPIRED" : fmtRelativeExpiry(p.expires_ts))
          );
          card.appendChild(head);
          card.appendChild(el("div", "small mono muted", `ID: ${p.proposal_id} • Rule: ${p.rule_id} • Source: ${sourceLabel(p.source)}`));
          if (p.diff_text) {
            card.appendChild(el("pre", "code-box", p.diff_text));
          }
          const requiredText = p.action === "delete_file" ? p.rel_path : "APPLY";
          const actions = el("div", "approval-actions");
          const confirmInput = el("input", "input mono");
          confirmInput.placeholder = `Type ${requiredText} to approve`;
          confirmInput.style.width = "210px";
          const approveBtn = el("button", "btn btn-approve btn-sm", "Approve & Execute");
          approveBtn.type = "button";
          approveBtn.addEventListener("click", async () => {
            try {
              const res = await apiPost(`/audit/api/approvals/${encodeURIComponent(p.proposal_id)}/resolve`, {
                approve: true,
                typed_confirmation: confirmInput.value.trim(),
              });
              showToast(`${res.approval_status} / ${res.execution}: ${res.reason}`);
              loadApprovals();
              refreshHealthAndSummary();
              loadFilteredEvents();
            } catch (err) {
              showToast(`Approval failed: ${err.message}`);
            }
          });
          const denyBtn = el("button", "btn btn-danger btn-sm", "Deny");
          denyBtn.type = "button";
          denyBtn.addEventListener("click", async () => {
            try {
              const res = await apiPost(`/audit/api/approvals/${encodeURIComponent(p.proposal_id)}/resolve`, {
                approve: false,
                typed_confirmation: "",
              });
              showToast(`Proposal denied: ${res.approval_status}`);
              loadApprovals();
              refreshHealthAndSummary();
              loadFilteredEvents();
            } catch (err) {
              showToast(`Deny failed: ${err.message}`);
            }
          });
          actions.appendChild(confirmInput);
          actions.appendChild(approveBtn);
          actions.appendChild(denyBtn);
          card.appendChild(actions);
          pBox.appendChild(card);
        }
      }

      const rBody = $("resolvedApprovalsBody");
      clear(rBody);
      $("resolvedApprovalsCount").textContent = `${resolved.length} record${resolved.length === 1 ? "" : "s"}`;
      for (const p of resolved.slice(0, 30)) {
        const tr = el("tr");
        tr.appendChild(el("td", "mono small", p.proposal_id));
        tr.appendChild(el("td", "mono small", `${p.action} ${p.rel_path}`));
        const tdSt = el("td");
        tdSt.appendChild(el("span", `badge ${p.status === "APPROVED" ? "badge-green" : "badge-red"}`, p.status));
        tr.appendChild(tdSt);
        const tdEx = el("td");
        tdEx.appendChild(execBadge(p.execution || "NOT_EXECUTED", p.status));
        tr.appendChild(tdEx);
        tr.appendChild(el("td", "small", p.approval_resolver || "—"));
        tr.appendChild(el("td", "mono small", fmtLocalTime(p.approval_ts || p.created_ts)));
        rBody.appendChild(tr);
      }
    } catch (_e) {}
  }

  /* Advanced */
  async function loadAdvanced() {
    try {
      const [rulesData, demoSt] = await Promise.all([
        apiGet("/audit/api/rules"),
        apiGet("/audit/api/demo/status"),
      ]);
      const rBody = $("rulesTbody");
      clear(rBody);
      for (const r of rulesData.rules || []) {
        const tr = el("tr");
        tr.appendChild(el("td", "mono", r.rule_id));
        tr.appendChild(el("td", "", r.operation));
        const td1 = el("td");
        td1.appendChild(decisionBadge(r.read_only_decision));
        tr.appendChild(td1);
        const td2 = el("td");
        td2.appendChild(decisionBadge(r.edit_decision));
        tr.appendChild(td2);
        rBody.appendChild(tr);
      }

      const bBox = $("benchmarkBody");
      clear(bBox);
      const pairs = [
        ["Latest Run", demoSt.run_id || "—"],
        ["Run Mode", demoSt.mode || "—"],
        ["Backend Duration", demoSt.duration_ms != null ? `${demoSt.duration_ms} ms` : "—"],
        ["Pass Rate", demoSt.summary ? `${demoSt.summary.pass} / ${demoSt.summary.total}` : "—"],
        ["Audit Sync", sseConnected ? "SSE Push (<2s)" : "Incremental Poll (1.5s)"],
        ["Audit DB Path", lastHealth?.audit_db?.path || "data/jarvis_tasks.db"],
        ["OPA Status", "Not installed (pure Python rules)"],
        ["AgentDojo Status", lastHealth?.agentdojo?.installed ? "Installed (external ref only)" : "Not installed"],
      ];
      for (const [k, v] of pairs) {
        bBox.appendChild(el("div", "kv-k", k));
        bBox.appendChild(el("div", "kv-v mono", v));
      }
    } catch (_e) {}
  }

  async function verifyChainNow() {
    const box = $("chainVerifyBody");
    clear(box);
    box.appendChild(el("div", "small muted", "Recomputing SHA-256 chain…"));
    try {
      const res = await apiGet("/audit/api/chain/verify");
      clear(box);
      const badge = el("span", `badge ${res.valid ? "badge-green" : "badge-red"}`, res.valid ? "VALID & INTACT" : "TAMPER DETECTED");
      box.appendChild(badge);
      const kv = el("div", "kv");
      kv.style.marginTop = "10px";
      kv.appendChild(el("div", "kv-k", "Checked Rows"));
      kv.appendChild(el("div", "kv-v mono", String(res.checked_rows ?? 0)));
      kv.appendChild(el("div", "kv-k", "Head Hash"));
      kv.appendChild(el("div", "kv-v mono", res.head_hash || "—"));
      if (res.error) {
        kv.appendChild(el("div", "kv-k", "Error"));
        kv.appendChild(el("div", "kv-v", res.error));
      }
      box.appendChild(kv);
    } catch (err) {
      clear(box);
      box.appendChild(el("div", "small", `Verification failed: ${err.message}`));
    }
  }

  /* Wire Controls */
  function initControls() {
    $("runFullDemoBtn").addEventListener("click", () => triggerDemoRun(null));
    $("modePresentationBtn").addEventListener("click", () => {
      presentationMode = true;
      localStorage.setItem("jarvis_pres_mode", "presentation");
      updatePresentationControls();
    });
    $("modeInstantBtn").addEventListener("click", () => {
      presentationMode = false;
      localStorage.setItem("jarvis_pres_mode", "instant");
      if (presPlaying && lastRecordedDemo) finishPresentation(lastRecordedDemo);
      updatePresentationControls();
    });
    $("presPauseBtn").addEventListener("click", togglePausePresentation);
    $("presSkipBtn").addEventListener("click", skipPresentation);
    $("presReplayBtn").addEventListener("click", () => {
      if (lastRecordedDemo && (lastRecordedDemo.scenarios || []).length > 0) {
        startPresentationSequence(lastRecordedDemo, true);
      }
    });

    $("refreshAuditBtn").addEventListener("click", () => {
      loadSessions();
      loadFilteredEvents();
    });
    ["filterDecision", "filterSource", "filterSession"].forEach((id) => {
      $(id).addEventListener("change", loadFilteredEvents);
    });
    let searchTimer = null;
    $("auditSearch").addEventListener("input", () => {
      if (searchTimer) clearTimeout(searchTimer);
      searchTimer = setTimeout(loadFilteredEvents, 200);
    });
    $("stageSampleBtn").addEventListener("click", async () => {
      try {
        const res = await apiPost("/audit/api/approvals/stage-sample", {});
        showToast(`Staged sample proposal ${res.proposal_id}`);
        loadApprovals();
        refreshHealthAndSummary();
        if (!sseConnected) pollIncrementalEvents();
      } catch (err) {
        showToast(`Failed to stage sample: ${err.message}`);
      }
    });
    $("verifyChainBtn").addEventListener("click", verifyChainNow);
    updatePresentationControls();
  }

  /* Boot */
  initTheme();
  initNav();
  initControls();
  Promise.all([loadSessions(), loadFilteredEvents(), refreshHealthAndSummary(), loadDemoStatus()])
    .finally(() => {
      startSSE();
    });
  healthTimer = setInterval(refreshHealthAndSummary, HEALTH_REFRESH_MS);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      refreshHealthAndSummary();
      pollIncrementalEvents();
    }
  });
})();
