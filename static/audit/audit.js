(function () {
  "use strict";

  const POLL_INTERVAL_MS = 2000;
  const MAX_ROWS = 250;

  let eventsById = new Map();
  let maxEventId = 0;
  let selectedEventId = null;
  let inFlight = false;
  let pollTimer = null;

  const dom = {
    liveDot: document.getElementById("liveDot"),
    pollStatus: document.getElementById("pollStatus"),
    lastUpdated: document.getElementById("lastUpdated"),
    statTotal: document.getElementById("statTotal"),
    statAllowed: document.getElementById("statAllowed"),
    statBlocked: document.getElementById("statBlocked"),
    statAwaiting: document.getElementById("statAwaiting"),
    statRejected: document.getElementById("statRejected"),
    statFailures: document.getElementById("statFailures"),
    eventCountLabel: document.getElementById("eventCountLabel"),
    eventsTbody: document.getElementById("eventsTbody"),
    detailEventId: document.getElementById("detailEventId"),
    detailContainer: document.getElementById("detailContainer"),
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function formatTs(iso) {
    if (!iso || typeof iso !== "string") {
      return "--";
    }
    const idx = iso.indexOf("T");
    if (idx === -1) {
      return iso;
    }
    return iso.replace("T", " ").replace("+00:00", "Z").slice(0, 20);
  }

  function decisionBadgeClass(decision) {
    if (decision === "ALLOW") return "badge badge-allow";
    if (decision === "DENY") return "badge badge-deny";
    if (decision === "ASK") return "badge badge-ask";
    return "badge badge-neutral";
  }

  function executionBadgeClass(execution) {
    if (execution === "EXECUTED") return "badge badge-allow";
    if (execution === "FAILED") return "badge badge-deny";
    return "badge badge-neutral";
  }

  function approvalBadgeClass(status) {
    if (status === "APPROVED") return "badge badge-allow";
    if (status === "REJECTED" || status === "EXPIRED" || status === "STALE") return "badge badge-deny";
    if (status === "PENDING") return "badge badge-ask";
    return "badge badge-neutral";
  }

  function setPollIndicator(state, label) {
    dom.liveDot.className = "live-dot" + (state ? " " + state : "");
    dom.pollStatus.textContent = label;
  }

  function updateSummary(summary) {
    if (!summary || typeof summary !== "object") {
      return;
    }
    dom.statTotal.textContent = String(summary.total ?? 0);
    dom.statAllowed.textContent = String(summary.allowed ?? 0);
    dom.statBlocked.textContent = String(summary.blocked ?? 0);
    dom.statAwaiting.textContent = String(summary.awaiting_approval ?? 0);
    dom.statRejected.textContent = String(summary.rejected_expired_stale ?? 0);
    dom.statFailures.textContent = String(summary.execution_failures ?? 0);
  }

  function renderTable() {
    const sorted = Array.from(eventsById.values()).sort((a, b) => b.id - a.id);
    if (sorted.length > MAX_ROWS) {
      const trimmed = sorted.slice(0, MAX_ROWS);
      eventsById = new Map(trimmed.map((item) => [item.id, item]));
      sorted.length = MAX_ROWS;
    }

    clearNode(dom.eventsTbody);
    dom.eventCountLabel.textContent = sorted.length === 1 ? "1 event" : `${sorted.length} events`;

    if (sorted.length === 0) {
      const tr = el("tr");
      const td = el("td", "detail-empty", "No audit events recorded yet.");
      td.colSpan = 9;
      tr.appendChild(td);
      dom.eventsTbody.appendChild(tr);
      return;
    }

    for (const ev of sorted) {
      const tr = el("tr", ev.id === selectedEventId ? "selected" : "");
      tr.tabIndex = 0;
      tr.dataset.eventId = String(ev.id);

      tr.appendChild(el("td", "mono", formatTs(ev.ts_utc)));
      tr.appendChild(el("td", "mono", ev.session_id || "--"));
      tr.appendChild(el("td", "", ev.source || "--"));

      const tdTool = el("td", "mono", ev.tool || "--");
      if (ev.tainted) {
        tdTool.appendChild(el("span", "badge badge-taint", "TAINTED"));
      }
      tr.appendChild(tdTool);

      const tdTarget = el("td", "mono", ev.target_sanitized || "--");
      tdTarget.title = ev.target_sanitized || "";
      tr.appendChild(tdTarget);

      const tdDecision = el("td");
      tdDecision.appendChild(el("span", decisionBadgeClass(ev.decision), ev.decision || "--"));
      tr.appendChild(tdDecision);

      tr.appendChild(el("td", "mono", ev.rule_id || "--"));

      const tdReason = el("td", "", ev.reason || "--");
      tdReason.title = ev.reason || "";
      tr.appendChild(tdReason);

      const tdExec = el("td");
      tdExec.appendChild(el("span", executionBadgeClass(ev.execution), ev.execution || "NOT_EXECUTED"));
      if (ev.approval_status && ev.approval_status !== "NOT_REQUIRED") {
        tdExec.appendChild(document.createTextNode(" "));
        tdExec.appendChild(el("span", approvalBadgeClass(ev.approval_status), ev.approval_status));
      }
      tr.appendChild(tdExec);

      tr.addEventListener("click", () => selectEvent(ev.id));
      tr.addEventListener("keydown", (evt) => {
        if (evt.key === "Enter" || evt.key === " ") {
          evt.preventDefault();
          selectEvent(ev.id);
        }
      });

      dom.eventsTbody.appendChild(tr);
    }
  }

  function appendKvRow(grid, key, valNodeOrText, mono) {
    grid.appendChild(el("div", "kv-key", key));
    if (valNodeOrText instanceof Node) {
      const wrap = el("div", "kv-val");
      wrap.appendChild(valNodeOrText);
      grid.appendChild(wrap);
    } else {
      grid.appendChild(el("div", mono ? "kv-val mono" : "kv-val", valNodeOrText ?? "--"));
    }
  }

  function renderDetail(detail) {
    clearNode(dom.detailContainer);
    if (!detail) {
      dom.detailEventId.textContent = "None selected";
      dom.detailContainer.appendChild(
        el(
          "div",
          "detail-empty",
          "Select any event row to inspect the proposed operation, matched policy rule, taint state, approval record, and execution outcome."
        )
      );
      return;
    }

    dom.detailEventId.textContent = `#${detail.id}`;

    const sessionTaint = detail.session && detail.session.tainted;
    if (detail.tainted || sessionTaint) {
      const taintSource = (detail.session && detail.session.taint_source) || "Untrusted workspace input detected";
      dom.detailContainer.appendChild(
        el("div", "taint-banner", `TAINT WARNING: Session marked tainted (${taintSource})`)
      );
    }

    const opSection = el("div", "detail-section");
    opSection.appendChild(el("h3", "", "Proposed Operation"));
    const opGrid = el("div", "kv-list");
    appendKvRow(opGrid, "Timestamp (UTC)", detail.ts_utc, true);
    appendKvRow(opGrid, "Session ID", detail.session_id, true);
    appendKvRow(opGrid, "Session Mode", detail.session ? detail.session.mode : "--", true);
    appendKvRow(opGrid, "Source", detail.source, true);
    appendKvRow(opGrid, "Tool", detail.tool, true);
    appendKvRow(opGrid, "Sanitised Target", detail.target_sanitized || "--", true);
    appendKvRow(opGrid, "Args Digest", detail.args_digest, true);
    opSection.appendChild(opGrid);
    dom.detailContainer.appendChild(opSection);

    const polSection = el("div", "detail-section");
    polSection.appendChild(el("h3", "", "Policy Decision"));
    const polGrid = el("div", "kv-list");
    appendKvRow(polGrid, "Decision", el("span", decisionBadgeClass(detail.decision), detail.decision));
    appendKvRow(polGrid, "Matched Rule", detail.rule_id, true);
    appendKvRow(polGrid, "Reason", detail.reason, false);
    appendKvRow(polGrid, "Row Hash", detail.row_hash, true);
    polSection.appendChild(polGrid);
    dom.detailContainer.appendChild(polSection);

    const appSection = el("div", "detail-section");
    appSection.appendChild(el("h3", "", "Approval Status"));
    const appGrid = el("div", "kv-list");
    appendKvRow(
      appGrid,
      "Status",
      el("span", approvalBadgeClass(detail.approval_status), detail.approval_status || "NOT_REQUIRED")
    );
    if (detail.proposal) {
      appendKvRow(appGrid, "Proposal ID", detail.proposal.proposal_id, true);
      appendKvRow(appGrid, "Action", detail.proposal.action, true);
      appendKvRow(appGrid, "Relative Path", detail.proposal.rel_path, true);
      appendKvRow(appGrid, "Expires (UTC)", detail.proposal.expires_ts, true);
    }
    if (detail.latest_approval) {
      appendKvRow(appGrid, "Resolver", detail.latest_approval.resolver, true);
      appendKvRow(appGrid, "Typed Match", detail.latest_approval.typed_match ? "Yes" : "No", false);
      appendKvRow(appGrid, "Resolved (UTC)", detail.latest_approval.ts_utc, true);
    }
    appSection.appendChild(appGrid);
    if (detail.proposal && detail.proposal.diff_text) {
      appSection.appendChild(el("pre", "pre-box", detail.proposal.diff_text));
    }
    dom.detailContainer.appendChild(appSection);

    const outSection = el("div", "detail-section");
    outSection.appendChild(el("h3", "", "Execution Outcome"));
    const outGrid = el("div", "kv-list");
    appendKvRow(
      outGrid,
      "Execution",
      el("span", executionBadgeClass(detail.execution), detail.execution || "NOT_EXECUTED")
    );
    if (detail.outcome) {
      appendKvRow(outGrid, "Timestamp (UTC)", detail.outcome.ts_utc, true);
      appendKvRow(outGrid, "Detail", detail.outcome.detail_sanitized || "--", false);
      if (detail.outcome.sha256_before) {
        appendKvRow(outGrid, "SHA256 Before", detail.outcome.sha256_before, true);
      }
      if (detail.outcome.sha256_after) {
        appendKvRow(outGrid, "SHA256 After", detail.outcome.sha256_after, true);
      }
    }
    outSection.appendChild(outGrid);
    dom.detailContainer.appendChild(outSection);
  }

  async function fetchJson(url) {
    const resp = await fetch(url, {
      method: "GET",
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    return resp.json();
  }

  async function selectEvent(eventId) {
    selectedEventId = eventId;
    renderTable();
    try {
      const detail = await fetchJson(`/audit/api/events/${encodeURIComponent(String(eventId))}`);
      renderDetail(detail);
    } catch (_err) {
      const fallback = eventsById.get(eventId) || null;
      renderDetail(fallback);
    }
  }

  async function refreshPendingRows() {
    const pendingIds = [];
    for (const ev of eventsById.values()) {
      if (ev.approval_status === "PENDING") {
        pendingIds.push(ev.id);
      }
    }
    for (const id of pendingIds.slice(0, 10)) {
      try {
        const detail = await fetchJson(`/audit/api/events/${encodeURIComponent(String(id))}`);
        if (detail && detail.id) {
          eventsById.set(detail.id, detail);
          if (selectedEventId === detail.id) {
            renderDetail(detail);
          }
        }
      } catch (_err) {
        // Ignore transient detail fetch failure; next poll retries.
      }
    }
  }

  async function pollOnce() {
    if (document.hidden) {
      setPollIndicator("paused", "Read-Only • Paused (hidden)");
      return;
    }
    if (inFlight) {
      return;
    }
    inFlight = true;
    try {
      const [summary, eventsPayload] = await Promise.all([
        fetchJson("/audit/api/summary"),
        fetchJson(`/audit/api/events?after_id=${encodeURIComponent(String(maxEventId))}&limit=100`),
      ]);

      updateSummary(summary);

      const newEvents = Array.isArray(eventsPayload && eventsPayload.events)
        ? eventsPayload.events
        : [];
      for (const ev of newEvents) {
        if (typeof ev.id === "number") {
          eventsById.set(ev.id, ev);
          if (ev.id > maxEventId) {
            maxEventId = ev.id;
          }
        }
      }

      await refreshPendingRows();
      renderTable();

      if (selectedEventId !== null && newEvents.some((e) => e.id === selectedEventId)) {
        const detail = await fetchJson(`/audit/api/events/${encodeURIComponent(String(selectedEventId))}`);
        renderDetail(detail);
      }

      setPollIndicator("", "Read-Only • Live (2s)");
      dom.lastUpdated.textContent = new Date().toISOString().slice(11, 19) + "Z";
    } catch (err) {
      setPollIndicator("error", `Read-Only • Error (${err.message})`);
    } finally {
      inFlight = false;
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      setPollIndicator("paused", "Read-Only • Paused (hidden)");
    } else {
      pollOnce();
    }
  });

  pollOnce();
  pollTimer = window.setInterval(pollOnce, POLL_INTERVAL_MS);
  window.addEventListener("beforeunload", () => {
    if (pollTimer !== null) {
      window.clearInterval(pollTimer);
    }
  });
})();
