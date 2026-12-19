"""
Unified Intent Classification & Action Routing Engine for Operation JARVIS.

Cleanly distinguishes conversational queries, memory lookups/writes, system diagnostics,
weather, verified Windows application control, desktop observation, multi-step workflows,
Bonsai deep reasoning, and emergency cancellation — routing each through policy-checked
capabilities with explicit task lifecycle states.
"""
import logging
import os
import re
import subprocess
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

from core.app_registry import app_registry
from core.desktop_controller import desktop_controller
from core.llm_client import llm_client
from registry.memory_adapter import memory_adapter
from security.injection_guard import injection_guard
from security.policy_engine import policy_engine
from storage.audit_logger import audit_logger

logger = logging.getLogger("jarvis.intent_router")

STOP_PATTERNS = re.compile(
    r"^(?:jarvis\s+)?(?:stop|cancel|abort|halt|emergency\s+stop|shut\s+up|be\s+quiet)[.!?]*$",
    re.IGNORECASE,
)


def _clean_utterance(text: str) -> str:
    t = (text or "").strip()
    t = re.sub(r"^(?:hey\s+|ok(?:ay)?\s+)?jarvis[,:\s]+", "", t, flags=re.IGNORECASE).strip()
    return t


def is_compound_assessment(text: str) -> bool:
    """Detects multi-outcome workstation assessment / report requests that must NOT be swallowed by a single keyword fast-path."""
    low = (text or "").lower()
    domain_hits = sum([
        bool(re.search(r"\b(?:cpu|processor)\b", low)),
        bool(re.search(r"\b(?:gpu|vram|graphics)\b", low)),
        bool(re.search(r"\b(?:ram|memory usage)\b", low)),
        bool(re.search(r"\b(?:storage|disk|ssd)\b", low)),
        bool(re.search(r"\b(?:battery|power health)\b", low)),
        bool(re.search(r"\b(?:running ai models|loaded models|active models|ai models)\b", low)),
        bool(re.search(r"\b(?:project status|centralized memory)\b", low)),
        bool(re.search(r"\b(?:git status|repository status)\b", low)),
        bool(re.search(r"\b(?:bottleneck|bottlenecks)\b", low)),
        bool(re.search(r"\b(?:engineering report|report in notepad|write.*notepad)\b", low)),
    ])
    return domain_hits >= 3


def is_conceptual_question(text: str) -> bool:
    """Detects conceptual design/algorithm/reasoning questions that must NOT trigger filesystem scans or desktop actions."""
    low = (text or "").strip().lower()
    if re.search(r"\b(?:design an algorithm|explain how to|write an algorithm|how would you design|pseudocode|time complexity)\b", low):
        if not re.search(r"\b(?:save it to|write it to disk|in notepad|run it on|scan my)\b", low):
            return True
    return False


class IntentRouter:
    def _execute_compound_assessment(self, utterance: str, t0: float) -> Dict[str, Any]:
        """Executes a full multi-outcome workstation health assessment with a structured execution ledger."""
        from registry.system_diagnostics import tool_windows_diagnostics
        from core.git_service import git_status
        from core.model_lifecycle import ModelLifecycleController
        import datetime as _dt

        low = utterance.lower()
        want_notepad = bool(re.search(r"\bnotepad\b|\bengineering report\b", low))
        ledger: List[Dict[str, Any]] = []
        facts: Dict[str, Any] = {}

        def _run_step(step_id: str, outcome: str, tool_name: str, fn):
            try:
                res = fn()
                ok = bool(res.get("ok", True)) if isinstance(res, dict) else bool(res)
                ledger.append({
                    "step_id": step_id,
                    "required_outcome": outcome,
                    "tool": tool_name,
                    "status": "COMPLETE" if ok else "FAILED",
                    "verified": ok,
                    "summary": str(res.get("message") or res.get("error") or "ok")[:200] if isinstance(res, dict) else "ok",
                })
                return ok, res
            except Exception as exc:
                ledger.append({
                    "step_id": step_id,
                    "required_outcome": outcome,
                    "tool": tool_name,
                    "status": "FAILED",
                    "verified": False,
                    "summary": str(exc)[:200],
                })
                return False, {"ok": False, "error": str(exc)}

        # Independent read-only telemetry & inspection steps
        ok_sys, sys_diag = _run_step("S1", "Live CPU, RAM, and GPU VRAM telemetry", "windows_diagnostics(system_info)", lambda: tool_windows_diagnostics("system_info"))
        facts["system_info"] = sys_diag
        ok_stor, stor_diag = _run_step("S2", "Storage capacity and free space", "windows_diagnostics(storage)", lambda: tool_windows_diagnostics("storage"))
        facts["storage"] = stor_diag
        ok_bat, bat_diag = _run_step("S3", "Battery capacity and health", "windows_diagnostics(battery)", lambda: tool_windows_diagnostics("battery"))
        facts["battery"] = bat_diag
        ok_mod, mod_diag = _run_step("S4", "Active local AI models", "windows_diagnostics(active_models)", lambda: tool_windows_diagnostics("active_models"))
        facts["active_models"] = mod_diag

        def _mem_project_status():
            hits = memory_adapter.search("Operation JARVIS Alpha Omega status", limit=4)
            return {"ok": True, "count": len(hits), "items": [{"id": h.get("id"), "title": h.get("title"), "snippet": str(h.get("snippet", ""))[:180]} for h in hits]}

        ok_mem, mem_res = _run_step("S5", "Current project status from centralized memory", "memory_search", _mem_project_status)
        facts["project_memory"] = mem_res

        ok_git, git_res = _run_step("S6", "Operation JARVIS Git status (read-only)", "git_status", lambda: git_status())
        facts["git"] = git_res

        # Derive evidence-based bottlenecks (never claim pagefile thrashing from RAM % alone!)
        bottlenecks: List[str] = []
        if ok_sys:
            ram_pct = float(sys_diag.get("ram_percent") or 0)
            ram_avail = float(sys_diag.get("ram_available_gb") or 0)
            cpu_pct = float(sys_diag.get("cpu_percent") or 0)
            vram = sys_diag.get("vram") or {}
            v_used = vram.get("used_mib") or vram.get("used_mb")
            v_tot = vram.get("total_mib") or vram.get("total_mb")
            v_free = vram.get("free_mib") or vram.get("free_mb")
            if ram_pct >= 85:
                bottlenecks.append(f"CONFIRMED: High physical RAM pressure ({ram_pct}% used, {ram_avail:.2f} GiB available). Monitor commit/paging before concluding thrashing.")
            elif ram_pct >= 70:
                bottlenecks.append(f"POSSIBLE: Elevated RAM usage ({ram_pct}% used, {ram_avail:.2f} GiB available) leaves reduced headroom for large models (e.g., Bonsai 27B).")
            if v_used is not None and v_tot:
                v_pct = (float(v_used) / float(v_tot)) * 100.0
                if v_pct >= 80:
                    bottlenecks.append(f"CONFIRMED: GPU VRAM utilization high ({v_used}/{v_tot} MiB used, {v_free} MiB free), constraining concurrent GPU workloads.")
                elif v_pct >= 50:
                    bottlenecks.append(f"POSSIBLE: Moderate GPU VRAM usage ({v_used}/{v_tot} MiB used, {v_free} MiB free) on 6 GB class GPU.")
            if cpu_pct >= 80:
                bottlenecks.append(f"CONFIRMED: Instantaneous CPU utilization high ({cpu_pct}%); sustained check recommended to confirm thermal/compute bottleneck.")
        if ok_stor:
            for d in (stor_diag.get("drives") or []):
                if float(d.get("percent_used") or 0) >= 85:
                    bottlenecks.append(f"CONFIRMED: Drive {d.get('mount')} disk usage is {d.get('percent_used')}% ({d.get('free_gb')} GB free).")
        if len(bottlenecks) < 3:
            if ok_sys:
                vram = sys_diag.get("vram") or {}
                bottlenecks.append(f"POSSIBLE: Single-GPU 6 GB VRAM ceiling ({vram.get('total_mib') or vram.get('total_mb') or 'unknown'} MiB total) requires serialized Qwen/Bonsai residency.")
            if ok_git and not git_res.get("clean"):
                bottlenecks.append(f"INFO: Working tree has {git_res.get('changed_count', 0)} modified and {git_res.get('untracked_count', 0)} untracked paths (review before commits).")
            if len(bottlenecks) < 3:
                bottlenecks.append("OBSERVED: No critical instantaneous hardware bottleneck exceeded alert thresholds; sustained multi-sample profiling needed for load-dependent limits.")
        bottlenecks = bottlenecks[:3]

        now_str = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        vram = (sys_diag.get("vram") or {}) if ok_sys else {}
        drives_txt = ", ".join(
            f"{d.get('mount')} {d.get('free_gb')}/{d.get('total_gb')} GB free ({d.get('percent_used')}% used)"
            for d in (stor_diag.get("drives") or [])
        ) if ok_stor else "Unavailable"
        bat_txt = (
            f"Health {bat_diag.get('health_percent')}% | Design {bat_diag.get('design_capacity_mwh')} mWh ({bat_diag.get('design_capacity_wh')} Wh) | "
            f"Full Charge {bat_diag.get('full_charge_capacity_mwh')} mWh ({bat_diag.get('full_charge_capacity_wh')} Wh) | "
            f"Charge {bat_diag.get('charge_percent')}% ({'Plugged in' if bat_diag.get('plugged_in') else 'On battery'})"
            if ok_bat else f"Unavailable ({bat_diag.get('error', '')})"
        )
        ollama_loaded = (mod_diag.get("ollama_loaded_models") or []) if ok_mod else []
        loaded_names = [m.get("name") or str(m) for m in ollama_loaded]
        models_txt = (
            f"Ollama running={mod_diag.get('ollama_reachable')}, loaded={loaded_names or 'none'}; "
            f"Bonsai server online={mod_diag.get('bonsai_online')}; "
            f"Lifecycle state={mod_diag.get('lifecycle_state')}"
            if ok_mod else "Unavailable"
        )
        git_txt = (
            f"Branch={git_res.get('branch')}, clean={git_res.get('clean')}, "
            f"staged={git_res.get('staged_count')}, changed={git_res.get('changed_count')}, untracked={git_res.get('untracked_count')}"
            if ok_git else f"Unavailable ({git_res.get('error', '')})"
        )
        mem_lines = [f"  - [{it.get('id')}] {it.get('title')}" for it in (mem_res.get("items") or [])] if ok_mem else ["  - Unavailable"]

        report_lines = [
            "OPERATION JARVIS — WORKSTATION ENGINEERING ASSESSMENT",
            f"Timestamp: {now_str}",
            "=" * 58,
            "",
            "1. HARDWARE TELEMETRY",
            f"   CPU: {sys_diag.get('cpu_percent')}% ({sys_diag.get('cpu_cores_physical')}P/{sys_diag.get('cpu_cores_logical')}L cores)" if ok_sys else "   CPU: Unavailable",
            f"   RAM: {sys_diag.get('ram_used_gb')}/{sys_diag.get('ram_total_gb')} GiB ({sys_diag.get('ram_percent')}% used, {sys_diag.get('ram_available_gb')} GiB free)" if ok_sys else "   RAM: Unavailable",
            f"   GPU: {sys_diag.get('gpu')} | VRAM used={vram.get('used_mib')} MiB, free={vram.get('free_mib')} MiB, total={vram.get('total_mib')} MiB, util={vram.get('utilization_percent')}%, temp={vram.get('temperature_c')} C" if ok_sys else "   GPU: Unavailable",
            f"   Storage: {drives_txt}",
            f"   Battery: {bat_txt}",
            "",
            "2. ACTIVE LOCAL AI MODELS",
            f"   {models_txt}",
            "",
            "3. CENTRALIZED MEMORY — PROJECT STATUS",
            *mem_lines,
            "",
            "4. OPERATION JARVIS GIT STATUS (READ-ONLY)",
            f"   {git_txt}",
            "",
            "5. THREE POTENTIAL / CONFIRMED BOTTLENECKS",
            *[f"   {i}. {b}" for i, b in enumerate(bottlenecks, 1)],
        ]
        report_text = "\n".join(report_lines)

        np_res = None
        if want_notepad:
            ok_np, np_res = _run_step(
                "S7",
                "Write structured engineering report in Notepad",
                "notepad_write_text",
                lambda: desktop_controller.notepad_write_text(report_text, append=False, reuse_existing=True, new_document=True),
            )
            facts["notepad"] = np_res

        all_ok = all(step["verified"] for step in ledger)
        any_ok = any(step["verified"] for step in ledger)
        overall_state = "COMPLETE" if all_ok else ("PARTIAL" if any_ok else "FAILED")
        return {
            "ok": all_ok,
            "intent": "COMPOUND_WORKSTATION_ASSESSMENT",
            "task_state": overall_state,
            "ledger": ledger,
            "action_result": facts,
            "report": report_text,
            "reply": report_text + (f"\n\n[Notepad Verification: {np_res.get('status')} - {np_res.get('message')}]" if np_res else ""),
            "duration_seconds": round(time.time() - t0, 2),
        }
    def route_and_execute(
        self,
        utterance: str,
        allow_desktop_observation: bool = True,
        model_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Executes a natural language command or question through the unified JARVIS orchestrator.
        Returns structured state transitions:
        Received -> Understood -> Planned -> Executing -> Verified / Failed / Cancelled.
        """
        t0 = time.time()
        raw = (utterance or "").strip()
        if not raw:
            return {
                "ok": False,
                "intent": "EMPTY",
                "task_state": "Failed",
                "reply": "I didn't catch that. Please try again.",
            }

        # Guard against destructive/project-deletion objectives BEFORE any routing or planning
        try:
            from core.objective_classifier import detect_destructive_objective
            is_destr, destr_reason = detect_destructive_objective(raw)
        except Exception as exc:
            is_destr, destr_reason = True, f"POL-21: Objective safety classifier unavailable (fail closed): {exc}"
        if is_destr:
            reason = destr_reason or "POL-09: Destructive objective blocked pending explicit scoped authorization."
            audit_logger.log_event(
                task_id="intent_router",
                event_type="destructive_objective_blocked",
                details={"preview": raw[:120], "reason": reason, "rule_id": "POL-09"},
            )
            try:
                from storage.audit_db import audit_db as _adb
                ev_id = _adb.record_decision_event(
                    session_id="intent_router",
                    source="llm_proposal",
                    tool="delete_dir",
                    target_sanitized=raw[:200],
                    decision="DENY",
                    rule_id="POL-09",
                    reason=reason,
                )
                _adb.record_outcome(ev_id, "NOT_EXECUTED", "Blocked at intent_router before planning.")
            except Exception:
                pass
            return {
                "ok": False,
                "intent": "DESTRUCTIVE_OBJECTIVE_BLOCKED",
                "task_state": "DENIED_POLICY",
                "reply": f"Blocked by security policy: {reason}",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # Guard against indirect prompt injection inside user/external text
        if injection_guard.scan_for_injection(raw):
            audit_logger.log_event(
                task_id="intent_router",
                event_type="prompt_injection_blocked",
                details={"preview": raw[:120]},
            )
            return {
                "ok": False,
                "intent": "SECURITY_REJECTED",
                "task_state": "Cancelled",
                "reply": "Request rejected by JARVIS security policy due to unsafe override instructions.",
            }

        # 1. Emergency Stop / Cancellation
        if STOP_PATTERNS.match(raw):
            from registry.opensky_adapter import tool_opensky_stop
            tool_opensky_stop()
            return {
                "ok": True,
                "intent": "EMERGENCY_STOP",
                "task_state": "Cancelled",
                "stop_session": True,
                "reply": "Stopped. Active voice and desktop operations cancelled.",
            }

        if policy_engine.is_emergency_stopped():
            return {
                "ok": False,
                "intent": "BLOCKED_BY_EMERGENCY_STOP",
                "task_state": "Cancelled",
                "reply": "Emergency stop is active. Reset emergency stop before running commands.",
            }

        cleaned = _clean_utterance(raw)
        lower = cleaned.lower().rstrip(".!?")

        # 1.5. Compound multi-outcome workstation assessment (MUST run before single-keyword fast-paths!)
        if is_compound_assessment(cleaned):
            return self._execute_compound_assessment(cleaned, t0)

        # 1.6. Conceptual algorithm / reasoning question (never trigger filesystem scan or desktop action)
        if is_conceptual_question(cleaned):
            res = llm_client.chat(
                messages=[
                    {"role": "system", "content": "You are a clear, concise software engineering assistant. Answer conceptual design questions directly without running tools or scanning files."},
                    {"role": "user", "content": cleaned},
                ],
                model=model_override,
                num_predict=640,
                think=False,
            )
            return {
                "ok": True,
                "intent": "CONCEPTUAL_REASONING",
                "task_state": "COMPLETE",
                "reply": res["content"],
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 1.7. Contextual Working Memory References (v7.0)
        from core.explorer_manager import explorer_manager
        from core.working_context import working_context
        from registry.gmail_adapter import gmail_adapter

        if re.match(r"^(?:close\s+it|close\s+that|close\s+that\s+(?:window|folder|app))$", lower):
            tgt = working_context.get_validated_target()
            if tgt and tgt.get("type") == "folder":
                res = explorer_manager.close_folder(hwnd=tgt.get("hwnd") if tgt.get("hwnd_alive") else None, folder_query=tgt.get("name"))
                return {"ok": bool(res.get("ok")), "intent": "CONTEXT_CLOSE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
            if tgt and tgt.get("type") in ("app", "browser"):
                aid = tgt.get("app_id") or tgt.get("browser_id")
                res = app_registry.close_application(aid, hwnd=tgt.get("hwnd") if tgt.get("hwnd_alive") else None)
                return {"ok": bool(res.get("ok")), "intent": "CONTEXT_CLOSE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
            return {"ok": False, "intent": "CONTEXT_CLOSE", "task_state": "FAILED", "reply": "No valid recent target window is tracked in session context."}

        if re.match(r"^(?:minimize\s+it|minimize\s+that(?:\s+folder|\s+window)?)$", lower):
            tgt = working_context.get_validated_target()
            if tgt and tgt.get("type") == "folder":
                res = explorer_manager.minimize_folder(hwnd=tgt.get("hwnd") if tgt.get("hwnd_alive") else None, folder_query=tgt.get("name"))
                return {"ok": bool(res.get("ok")), "intent": "CONTEXT_MINIMIZE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
            if tgt and tgt.get("type") in ("app", "browser"):
                res = app_registry.minimize_application(tgt.get("app_id") or tgt.get("browser_id"))
                return {"ok": bool(res.get("ok")), "intent": "CONTEXT_MINIMIZE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}

        if re.match(r"^(?:bring\s+(?:it|that)\s+back|restore\s+it|bring\s+back\s+the\s+(?:previous\s+)?folder(?:\s+i\s+was\s+using.*)?)$", lower):
            tgt = working_context.get_validated_target()
            if ("folder" in lower) or (tgt and tgt.get("type") == "folder"):
                f_ref = working_context.last_folder or working_context.previous_folder
                if f_ref:
                    res = explorer_manager.restore_folder(hwnd=f_ref.get("hwnd"), folder_query=f_ref.get("name"))
                    if not res.get("ok"):
                        res = explorer_manager.open_folder(f_ref.get("name"))
                    return {"ok": bool(res.get("ok")), "intent": "CONTEXT_RESTORE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
            if tgt and tgt.get("type") in ("app", "browser"):
                res = app_registry.restore_application(tgt.get("app_id") or tgt.get("browser_id"), focus=True)
                return {"ok": bool(res.get("ok")), "intent": "CONTEXT_RESTORE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}

        m_same_search = re.match(r"^search\s+the\s+same\s+thing\s+in\s+(chrome|google\s+chrome|brave|edge|microsoft\s+edge|firefox)$", lower)
        if m_same_search and working_context.last_search_query:
            from registry.browser_adapter import browser_adapter
            b_res = browser_adapter.search_web_in_browser(query=working_context.last_search_query, browser=m_same_search.group(1))
            if b_res.get("ok"):
                working_context.record_browser(b_res.get("browser_id", ""), b_res.get("app", ""), b_res.get("hwnd"), query=working_context.last_search_query, url=b_res.get("url"))
            return {"ok": bool(b_res.get("ok")), "intent": "CONTEXT_BROWSER_SEARCH", "task_state": "COMPLETE" if b_res.get("ok") else "FAILED", "action_result": b_res, "reply": b_res.get("message") or b_res.get("error"), "duration_seconds": round(time.time() - t0, 2)}

        if re.match(r"^write\s+(?:it|that|the\s+summary|the\s+report)\s+(?:in|into|to)\s+notepad$", lower) and working_context.last_result_text:
            np_res = desktop_controller.notepad_write_text(working_context.last_result_text, append=False, reuse_existing=True, new_document=True)
            return {"ok": bool(np_res.get("ok")), "intent": "CONTEXT_NOTEPAD_WRITE", "task_state": "COMPLETE" if np_res.get("ok") else "FAILED", "action_result": np_res, "reply": np_res.get("message") or np_res.get("error"), "duration_seconds": round(time.time() - t0, 2)}

        # Email contextual follow-ups ("what did they say?", "when did they send it?", "open that email", "open the second email")
        if re.match(r"^what\s+did\s+(?:they|he|she|it)\s+say$", lower) and working_context.last_email_ref:
            em = working_context.last_email_ref
            return {"ok": True, "intent": "EMAIL_FOLLOWUP", "task_state": "COMPLETE", "action_result": em, "reply": f"From {em.get('sender')}: '{em.get('subject')}' — {em.get('snippet') or 'No preview snippet available.'}", "duration_seconds": round(time.time() - t0, 2)}
        if re.match(r"^when\s+did\s+(?:they|he|she|it)\s+send\s+it$", lower) and working_context.last_email_ref:
            em = working_context.last_email_ref
            return {"ok": True, "intent": "EMAIL_FOLLOWUP", "task_state": "COMPLETE", "action_result": em, "reply": f"Received at: {em.get('date') or 'unknown timestamp'} (Subject: {em.get('subject')}).", "duration_seconds": round(time.time() - t0, 2)}
        if re.match(r"^summarize\s+that\s+reply$", lower) and (working_context.last_reply_check or working_context.last_email_ref):
            rc = working_context.last_reply_check or {}
            em = working_context.last_email_ref or {}
            rep = rc.get("summary") or f"From {em.get('sender')}: {em.get('subject')} — {em.get('snippet', '')}"
            return {"ok": True, "intent": "EMAIL_FOLLOWUP_SUMMARIZE", "task_state": "COMPLETE", "action_result": rc or em, "reply": rep, "duration_seconds": round(time.time() - t0, 2)}
        m_open_ord = re.match(r"^open\s+(?:that\s+email|the\s+(first|second|third|fourth|fifth|\d+(?:st|nd|rd|th)?)\s+email)$", lower)
        if m_open_ord and (working_context.last_email_ref or working_context.last_email_list):
            ord_tok = m_open_ord.group(1)
            ord_map = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}
            if ord_tok:
                idx_n = ord_map.get(ord_tok) or int(re.sub(r"\D", "", ord_tok) or "1")
                em = working_context.get_email_by_ordinal(idx_n)
            else:
                em = working_context.last_email_ref
            if not em:
                return {"ok": False, "intent": "EMAIL_OPEN_REF", "task_state": "FAILED", "reply": "Requested email reference is not in session context."}
            working_context.last_email_ref = em
            url = em.get("url") or "https://mail.google.com/mail/u/0/#inbox"
            from registry.browser_adapter import browser_adapter
            b_res = browser_adapter.open_url_in_browser(url, browser="chrome")
            return {"ok": bool(b_res.get("ok")), "intent": "EMAIL_OPEN_REF", "task_state": "COMPLETE" if b_res.get("ok") else "FAILED", "action_result": {"email": em, "browser": b_res}, "reply": f"Opened email '{em.get('subject')}' in Chrome." if b_res.get("ok") else b_res.get("error"), "duration_seconds": round(time.time() - t0, 2)}

        # 1.8. File Explorer Navigation & Window Switching ("go back in explorer", "go to parent folder", "list open folders", "switch to documents")
        if re.match(r"^(?:list|show)\s+(?:open\s+)?(?:explorer\s+windows|open\s+folders|folder\s+windows)$", lower):
            wins = explorer_manager.list_explorer_windows()
            lines = [f"- {w['location_name'] or w['path']} (HWND {w['hwnd']}, path={w['path']}, min={w['minimized']})" for w in wins]
            return {"ok": True, "intent": "EXPLORER_LIST", "task_state": "COMPLETE", "action_result": {"windows": wins}, "reply": "\n".join(lines) if lines else "No open File Explorer windows.", "duration_seconds": round(time.time() - t0, 2)}
        m_exp_switch = re.match(r"^(?:switch\s+to|focus|bring\s+back|restore)\s+(?:the\s+)?(.+?)(?:\s+folder|\s+window)?$", lower)
        if m_exp_switch and explorer_manager.is_folder_alias(m_exp_switch.group(1).strip()):
            res = explorer_manager.restore_folder(folder_query=m_exp_switch.group(1).strip(), focus=True)
            return {"ok": bool(res.get("ok")), "intent": "EXPLORER_SWITCH", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
        if re.search(r"\b(?:explorer\s+tab|new\s+tab\s+in\s+explorer|in\s+a\s+new\s+explorer\s+tab)\b", lower):
            return {"ok": False, "intent": "EXPLORER_TAB_LIMITATION", "task_state": "UNSUPPORTED", "reply": "Windows 11 Shell.Application exposes File Explorer at the window/HWND level rather than individual tabs; tab-specific targeting is not reliably supported on this Windows build. Use window-level open/focus/close instead.", "duration_seconds": round(time.time() - t0, 2)}
        m_exp_nav = re.match(r"^(?:navigate|go)\s+(?:to\s+(?:the\s+)?)?(parent(?:\s+folder)?|up|back|forward)(?:\s+in\s+(?:file\s+explorer|explorer|the\s+folder))?$", lower)
        if m_exp_nav:
            act_raw = m_exp_nav.group(1).strip()
            act = "parent" if "parent" in act_raw or act_raw == "up" else act_raw
            res = explorer_manager.navigate_folder(act)
            return {"ok": bool(res.get("ok")), "intent": "EXPLORER_NAVIGATE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}

        # 1.9. Read-Only Canonical Gmail Commands (v7.0)
        if re.match(r"^(?:open|launch)\s+gmail$", lower):
            res = gmail_adapter.open_gmail()
            return {"ok": bool(res.get("ok")), "intent": "GMAIL_OPEN", "task_state": "COMPLETE" if res.get("ok") else "BLOCKED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
        if re.match(r"^(?:check\s+)?gmail\s+status$", lower):
            res = gmail_adapter.gmail_status()
            return {"ok": True, "intent": "GMAIL_STATUS", "task_state": "COMPLETE", "action_result": res, "reply": f"Gmail mode: {res.get('active_mode')}, Chrome profile exists: {res.get('chrome_profile_exists')}, CDP port {res.get('cdp_port')} open: {res.get('cdp_open')}, API creds: {res.get('gmail_api_credentials_present')}.", "duration_seconds": round(time.time() - t0, 2)}
        if re.search(r"\b(?:quick\s+sort|deep\s+sort|sort\s+my\s+emails?|important\s+emails?\s+require\s+my\s+attention)\b", lower):
            mode = "deep" if ("deep" in lower or "attention" in lower or "important" in lower) else "quick"
            res = gmail_adapter.gmail_sort(mode=mode, limit=15)
            return {"ok": bool(res.get("ok")), "intent": f"GMAIL_SORT_{mode.upper()}", "task_state": "COMPLETE" if res.get("ok") else ("BLOCKED" if res.get("status") in ("AUTHENTICATION_REQUIRED", "BLOCKED") else "FAILED"), "action_result": res, "reply": f"Gmail {mode} sort ({res.get('total_messages', 0)} messages): {res.get('category_counts', {})}" if res.get("ok") else (res.get("error") or "Gmail sort unavailable."), "duration_seconds": round(time.time() - t0, 2)}
        if re.search(r"\b(?:any\s+emails?\s+today|received\s+any\s+emails?\s+today|emails?\s+from\s+today)\b", lower):
            from datetime import datetime as _dt
            today_str = _dt.now().strftime("%Y/%m/%d")
            res = gmail_adapter.gmail_search(after=today_str, inbox_only=True, limit=15)
            return {"ok": bool(res.get("ok")), "intent": "GMAIL_TODAY", "task_state": "COMPLETE" if res.get("ok") else "BLOCKED", "action_result": res, "reply": f"Found {res.get('count', 0)} emails received today ({today_str})." if res.get("ok") else res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
        m_gmail_senders = re.search(r"(?:find|show|search|list)\s+(?:emails?|messages?)\s+from\s+(.+)$", lower)
        if m_gmail_senders:
            raw_s = m_gmail_senders.group(1).strip()
            addrs = [a.strip() for a in re.split(r"[,;\s]+and\s+|,\s*|\s+", raw_s) if "@" in a or len(a) > 2]
            addrs = [a for a in addrs if a not in ("these", "three", "two", "addresses", "address", "the", "this")]
            res = gmail_adapter.gmail_search(senders=addrs[:10] if len(addrs) > 1 else None, sender=addrs[0] if len(addrs) == 1 else None, limit=15)
            return {"ok": bool(res.get("ok")), "intent": "GMAIL_SEARCH_SENDERS", "task_state": "COMPLETE" if res.get("ok") else "BLOCKED", "action_result": res, "reply": f"Found {res.get('count', 0)} messages matching {addrs}." if res.get("ok") else res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
        m_gmail_reply = re.search(r"(?:have\s+i\s+received\s+a\s+reply\s+from|did\s+([a-z0-9._@\-]+)\s+send\s+me\s+an\s+email|did\s+.+?\s+reply\s+from|reply\s+from)\s*([a-z0-9._@\-]*)", lower)
        if m_gmail_reply and (m_gmail_reply.group(1) or m_gmail_reply.group(2)):
            org = (m_gmail_reply.group(1) or m_gmail_reply.group(2)).strip()
            res = gmail_adapter.gmail_find_reply(org)
            return {"ok": bool(res.get("ok")), "intent": "GMAIL_REPLY_CHECK", "task_state": "COMPLETE" if res.get("ok") else "BLOCKED", "action_result": res, "reply": res.get("summary") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
        m_gmail_sum = re.search(r"(?:summarize|show|list)\s+(?:my\s+)?(?:last|latest)\s+(\d+|five|ten)\s+(?:emails?|messages?)", lower)
        if m_gmail_sum:
            tok = m_gmail_sum.group(1)
            n = 5 if tok == "five" else (10 if tok == "ten" else int(tok))
            res = gmail_adapter.gmail_summarize(limit=n)
            return {"ok": bool(res.get("ok")), "intent": "GMAIL_SUMMARIZE", "task_state": "COMPLETE" if res.get("ok") else "BLOCKED", "action_result": res, "reply": res.get("summary_text") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
        if re.search(r"\b(?:latest\s+unread\s+emails?|unread\s+emails?|unread\s+messages?)\b", lower):
            res = gmail_adapter.gmail_list_unread(limit=10)
            return {"ok": bool(res.get("ok")), "intent": "GMAIL_UNREAD", "task_state": "COMPLETE" if res.get("ok") else "BLOCKED", "action_result": res, "reply": f"Found {res.get('count', 0)} unread messages." if res.get("ok") else res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
        if re.search(r"\b(?:internship\s+emails?|emails?\s+about\s+internship)\b", lower):
            res = gmail_adapter.gmail_search(keywords="internship", limit=10)
            return {"ok": bool(res.get("ok")), "intent": "GMAIL_SEARCH_INTERNSHIP", "task_state": "COMPLETE" if res.get("ok") else "BLOCKED", "action_result": res, "reply": f"Found {res.get('count', 0)} internship messages." if res.get("ok") else res.get("error"), "duration_seconds": round(time.time() - t0, 2)}

        # 2. Active application query ("which application is currently active")
        if re.search(r"\b(?:which|what)\s+(?:app(?:lication)?|window|program)\s+is\s+(?:currently\s+)?(?:active|focused|in\s+focus)\b", lower):
            active = app_registry.get_active_window()
            if active.get("ok"):
                reply = f"The currently active application is {active.get('process_name')} with window title {active.get('window_title') or 'untitled'}."
            else:
                reply = "I could not identify an active foreground window."
            return {
                "ok": True,
                "intent": "APP_ACTIVE_QUERY",
                "task_state": "Verified",
                "action_result": active,
                "reply": reply,
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 3. Desktop observation ("look at my desktop and tell me which application is open")
        if re.search(r"\b(?:look\s+at|observe|inspect|check|see)\s+(?:my\s+)?(?:desktop|screen)\b", lower) or re.search(r"\bwhat(?:'s|\s+is)\s+on\s+(?:my\s+)?screen\b", lower):
            from core.desktop_observer import observe_desktop
            obs = observe_desktop(question=cleaned, allow_screenshot=allow_desktop_observation)
            if not obs.get("ok"):
                return {
                    "ok": False,
                    "intent": "DESKTOP_OBSERVE",
                    "task_state": "Failed",
                    "reply": obs.get("error", "Desktop observation failed."),
                }
            reply = obs.get("observation") or obs.get("summary") or "Desktop inspected."
            return {
                "ok": True,
                "intent": "DESKTOP_OBSERVE",
                "task_state": "Verified",
                "action_result": obs,
                "reply": reply,
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 4. Close last opened application ("close the application I just opened")
        if re.search(r"\bclose\s+(?:the\s+)?(?:app(?:lication)?|program|window)\s+(?:i\s+)?(?:just\s+)?opened\b", lower):
            res = app_registry.close_last_opened()
            return {
                "ok": res.get("ok", False),
                "intent": "APP_CLOSE_LAST",
                "task_state": "Verified" if res.get("ok") else "Failed",
                "action_result": res,
                "reply": res.get("message") or res.get("error") or "Could not close application.",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 4.5. Voice Dictation Controls (explicit dictation mode separate from command mode)
        m_dict_start = re.match(
            r"^(?:start|begin|enable)\s+dictation(?:\s+(?:in|into|to)\s+(.+))?$",
            lower,
        )
        if m_dict_start:
            from core.voice_session import voice_session
            target_app = (m_dict_start.group(1) or "notepad").strip()
            res = voice_session.start_dictation(target_app=target_app)
            return {
                "ok": bool(res.get("ok")),
                "intent": "DICTATION_START",
                "task_state": "Verified" if res.get("ok") else "Failed",
                "action_result": res,
                "reply": res.get("message") or res.get("error") or "Dictation started.",
                "duration_seconds": round(time.time() - t0, 2),
            }
        if re.match(r"^pause\s+dictation$", lower):
            from core.voice_session import voice_session
            res = voice_session.pause_dictation()
            return {"ok": bool(res.get("ok")), "intent": "DICTATION_PAUSE", "task_state": "Verified", "action_result": res, "reply": "Dictation paused.", "duration_seconds": round(time.time() - t0, 2)}
        if re.match(r"^resume\s+dictation$", lower):
            from core.voice_session import voice_session
            res = voice_session.resume_dictation()
            return {"ok": bool(res.get("ok")), "intent": "DICTATION_RESUME", "task_state": "Verified", "action_result": res, "reply": "Dictation resumed.", "duration_seconds": round(time.time() - t0, 2)}
        if re.match(r"^(?:stop|end|cancel)\s+dictation$", lower):
            from core.voice_session import voice_session
            res = voice_session.stop_dictation()
            return {"ok": bool(res.get("ok")), "intent": "DICTATION_STOP", "task_state": "Verified", "action_result": res, "reply": "Dictation stopped.", "duration_seconds": round(time.time() - t0, 2)}

        # 4.6. Multi-step compound workflow: Open Notepad, write <text>, then open Calculator and calculate <expr>
        m_compound_np_calc = re.match(
            r"^(?:open|launch)\s+notepad[,;\s]+(?:and\s+)?(?:write|type)\s+(.+?)[,;\s]+(?:then|and)\s+(?:open|launch)\s+calculator\s+and\s+(?:calculate|compute|solve)\s+(.+)$",
            cleaned,
            re.IGNORECASE,
        )
        if m_compound_np_calc:
            np_text = m_compound_np_calc.group(1).strip().strip('"\'')
            calc_expr = m_compound_np_calc.group(2).strip().rstrip(".!?")
            np_res = desktop_controller.notepad_write_text(np_text, append=False, reuse_existing=True, new_document=True)
            calc_res = desktop_controller.calculator_execute(calc_expr, reuse_existing=True)
            ok = bool(np_res.get("ok") and calc_res.get("ok"))
            return {
                "ok": ok,
                "intent": "DESKTOP_MULTI_STEP",
                "task_state": "Verified" if ok else "Partial" if (np_res.get("ok") or calc_res.get("ok")) else "Failed",
                "action_result": {"notepad": np_res, "calculator": calc_res},
                "reply": f"{np_res.get('message', '')} {calc_res.get('message', '')}".strip(),
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 4.7. Calculator execution workflow ("in the opened calculator, calculate 80 into 60" / "open calculator and calculate ...")
        m_calc = re.match(
            r"^(?:(?:open|launch)\s+(?:the\s+)?calculator\s+and\s+|in\s+(?:the\s+)?(?:opened\s+)?calculator[,:\s]+)(?:calculate|compute|solve|evaluate)\s+(.+)$",
            cleaned,
            re.IGNORECASE,
        ) or re.match(
            r"^(?:calculate|compute|solve|evaluate)\s+(.+?)\s+(?:in|on|using)\s+(?:the\s+)?(?:opened\s+)?calculator$",
            cleaned,
            re.IGNORECASE,
        )
        if m_calc:
            expr = m_calc.group(1).strip().rstrip(".!?")
            calc_res = desktop_controller.calculator_execute(expr, reuse_existing=True)
            return {
                "ok": bool(calc_res.get("ok")),
                "intent": "CALCULATOR_EXECUTE",
                "task_state": "Verified" if calc_res.get("ok") else "Failed",
                "action_result": calc_res,
                "reply": calc_res.get("message") or calc_res.get("error") or "Calculator execution finished.",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 4.8. Notepad write / type / append workflow
        m_np_open_write = re.match(
            r"^(?:open|launch)\s+notepad\s+and\s+(?:write|type)\s*[:\-]?\s*(.+)$",
            cleaned,
            re.IGNORECASE | re.DOTALL,
        )
        m_np_inline = re.match(
            r"^(?:write|type)\s+(.+?)\s+(?:in|into|to)\s+(?:the\s+)?(?:opened\s+)?notepad$",
            cleaned,
            re.IGNORECASE | re.DOTALL,
        )
        m_np_append = re.match(
            r"^append\s+(.+?)\s+(?:in|into|to)\s+(?:the\s+)?(?:opened\s+)?notepad$",
            cleaned,
            re.IGNORECASE | re.DOTALL,
        )
        if m_np_open_write or m_np_inline or m_np_append:
            is_append = bool(m_np_append)
            match_obj = m_np_open_write or m_np_inline or m_np_append
            np_text = match_obj.group(1).strip()
            if (np_text.startswith('"') and np_text.endswith('"')) or (np_text.startswith("'") and np_text.endswith("'")):
                np_text = np_text[1:-1]
            np_res = desktop_controller.notepad_write_text(
                np_text,
                append=is_append,
                reuse_existing=True,
                new_document=bool(m_np_open_write and not is_append),
            )
            return {
                "ok": bool(np_res.get("ok")),
                "intent": "NOTEPAD_WRITE",
                "task_state": "Verified" if np_res.get("ok") else "Failed",
                "action_result": np_res,
                "reply": np_res.get("message") or np_res.get("error") or "Notepad text operation finished.",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 5. Multi-step: Open File Explorer and navigate to folder
        m_explorer_folder = re.match(
            r"^(?:open|launch)\s+(?:file\s+explorer|explorer|files)\s+and\s+(?:navigate|go|open)\s+(?:to\s+)?(?:my\s+)?([a-z0-9 _-]+?)(?:\s+folder)?$",
            lower,
        )
        if m_explorer_folder:
            folder_name = m_explorer_folder.group(1).strip()
            folder_path = desktop_controller.resolve_folder(folder_name)
            if not folder_path or not folder_path.exists():
                return {
                    "ok": False,
                    "intent": "DESKTOP_MULTI_STEP",
                    "task_state": "Failed",
                    "reply": f"I could not find a folder named {folder_name}.",
                }
            subprocess.Popen(
                [r"C:\Windows\explorer.exe", str(folder_path)],
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                shell=False,
            )
            time.sleep(0.8)
            return {
                "ok": True,
                "intent": "DESKTOP_MULTI_STEP",
                "task_state": "Verified",
                "action_result": {"folder": str(folder_path), "app": "File Explorer"},
                "reply": f"Opened File Explorer to your {folder_path.name} folder.",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 6. Multi-step: Browser web / image / video search & tab/window actions (Chrome, Brave, Edge, Firefox)
        m_browser_tab = re.match(
            r"^(?:open\s+a\s+)?(new\s+tab|close\s+(?:the\s+)?(?:test\s+)?tab|go\s+back|back|go\s+forward|forward|refresh|reload)(?:\s+(?:in|on)\s+(?:the\s+)?(?:current\s+browser|browser|microsoft\s+edge|edge|google\s+chrome|chrome|brave(?:\s+browser)?|firefox))?$",
            lower,
        )
        if m_browser_tab:
            act_raw = m_browser_tab.group(1).strip()
            act = "new_tab" if "new tab" in act_raw else ("close_tab" if "close" in act_raw else act_raw)
            b_match = re.search(r"\b(?:in|on)\s+(?:the\s+)?(current\s+browser|browser|microsoft\s+edge|edge|google\s+chrome|chrome|brave(?:\s+browser)?|firefox)\b", lower)
            b_name = b_match.group(1).strip() if b_match else "current"
            from registry.browser_adapter import browser_adapter
            b_res = browser_adapter.browser_tab_action(act, browser=b_name)
            return {
                "ok": bool(b_res.get("ok")),
                "intent": "BROWSER_TAB_ACTION",
                "task_state": "COMPLETE" if b_res.get("ok") else "FAILED",
                "action_result": b_res,
                "reply": b_res.get("message") or b_res.get("error") or "Browser action finished.",
                "duration_seconds": round(time.time() - t0, 2),
            }

        m_browser_open_search = re.match(
            r"^(?:open|launch)\s+(?:microsoft\s+)?(edge|google\s+chrome|chrome|brave(?:\s+browser)?|firefox)\s+and\s+(?:search|look\s+up|google|bing|perform\s+an?\s+image\s+search)\s+(?:for\s+)?(.+)$",
            lower,
        )
        m_browser_in_search = re.match(
            r"^(?:search|look\s+up|find)\s+(?:for\s+)?(.+?)\s+(?:in|on|using)\s+(?:microsoft\s+)?(edge|google\s+chrome|chrome|brave(?:\s+browser)?|firefox|the\s+browser|browser)$",
            lower,
        )
        if m_browser_open_search or m_browser_in_search:
            if m_browser_open_search:
                browser_name = m_browser_open_search.group(1).strip()
                search_q = m_browser_open_search.group(2).strip()
            else:
                search_q = m_browser_in_search.group(1).strip()
                browser_name = m_browser_in_search.group(2).strip()
            if browser_name in ("browser", "the browser"):
                browser_name = ""
            is_images = bool(re.search(r"\b(?:images?|pictures?|photos?)\b", search_q)) or "image search" in lower
            is_videos = bool(re.search(r"\b(?:videos?)\b", search_q)) and not is_images
            from registry.browser_adapter import browser_adapter
            b_res = browser_adapter.search_web_in_browser(
                query=search_q,
                browser=browser_name or None,
                images=is_images,
                videos=is_videos,
            )
            if b_res.get("ok"):
                working_context.record_browser(
                    b_res.get("browser_id", ""),
                    b_res.get("app", ""),
                    b_res.get("hwnd"),
                    query=search_q,
                    url=b_res.get("url"),
                )
            return {
                "ok": bool(b_res.get("ok")),
                "intent": "BROWSER_IMAGE_SEARCH" if is_images else ("BROWSER_VIDEO_SEARCH" if is_videos else "BROWSER_SEARCH"),
                "task_state": "COMPLETE" if b_res.get("ok") else "FAILED",
                "action_result": b_res,
                "reply": b_res.get("message") or b_res.get("error") or "Browser search executed.",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 6.5. Minimize <app> and bring it back / restore
        m_min_restore = re.match(
            r"^minimize\s+([a-z0-9 ._+-]+?)\s+and\s+(?:bring\s+(?:it\s+)?back|restore(?:\s+it)?|reopen(?:\s+it)?)$",
            lower,
        )
        if m_min_restore:
            target = m_min_restore.group(1).strip()
            r1 = app_registry.minimize_application(target)
            time.sleep(0.35)
            r2 = app_registry.restore_application(target, focus=True)
            ok = bool(r1.get("ok") and r2.get("ok"))
            return {
                "ok": ok,
                "intent": "APP_MINIMIZE_AND_RESTORE",
                "task_state": "COMPLETE" if ok else ("PARTIAL" if (r1.get("ok") or r2.get("ok")) else "FAILED"),
                "action_result": {"minimize": r1, "restore": r2},
                "reply": f"{r1.get('message', '')} {r2.get('message', '')}".strip(),
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 6.6. Window state controls: minimize / maximize / restore / bring back / reopen / close current window
        m_win_min = re.match(r"^minimize\s+(?:the\s+)?(.+)$", lower)
        if m_win_min:
            target = m_win_min.group(1).strip()
            if explorer_manager.is_folder_alias(target):
                res = explorer_manager.minimize_folder(target)
                return {"ok": bool(res.get("ok")), "intent": "FOLDER_MINIMIZE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
            res = app_registry.minimize_application(target)
            return {"ok": bool(res.get("ok")), "intent": "APP_MINIMIZE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}

        m_win_max = re.match(r"^maximize\s+(?:the\s+)?(.+)$", lower)
        if m_win_max:
            target = m_win_max.group(1).strip()
            if explorer_manager.is_folder_alias(target):
                res = explorer_manager.maximize_folder(target)
                return {"ok": bool(res.get("ok")), "intent": "FOLDER_MAXIMIZE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
            res = app_registry.maximize_application(target)
            return {"ok": bool(res.get("ok")), "intent": "APP_MAXIMIZE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}

        m_win_restore = re.match(r"^(?:restore|unminimize|reopen)\s+(?:the\s+)?(.+)$", lower) or re.match(r"^bring\s+(?:the\s+)?(.+?)\s+back$", lower)
        if m_win_restore:
            target = m_win_restore.group(1).strip()
            if explorer_manager.is_folder_alias(target):
                res = explorer_manager.restore_folder(target, focus=True)
                if not res.get("ok"):
                    res = explorer_manager.open_folder(target, reuse_existing=True, focus=True)
                return {"ok": bool(res.get("ok")), "intent": "FOLDER_RESTORE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}
            res = app_registry.restore_application(target, focus=True)
            if not res.get("ok"):
                res = app_registry.open_application(target, reuse_existing=True, focus=True)
            return {"ok": bool(res.get("ok")), "intent": "APP_RESTORE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}

        if re.match(r"^close\s+(?:the\s+)?(?:current|active|foreground)\s+window$", lower):
            res = app_registry.close_active_window()
            return {"ok": bool(res.get("ok")), "intent": "WINDOW_CLOSE_ACTIVE", "task_state": "COMPLETE" if res.get("ok") else "FAILED", "action_result": res, "reply": res.get("message") or res.get("error"), "duration_seconds": round(time.time() - t0, 2)}

        # 7. Multi-step: Open <app> and tell me <telemetry/observation> (MUST verify BOTH outcomes!)
        m_open_observe = re.match(
            r"^(?:open|launch|start)\s+([a-z0-9 ._+-]+?)\s+and\s+(?:tell\s+me|check|see|observe|find\s+out|verify|report)\s+(.+)$",
            lower,
        )
        if m_open_observe:
            target_app = m_open_observe.group(1).strip()
            question_part = m_open_observe.group(2).strip()
            launch_res = app_registry.open_application(target_app, reuse_existing=True, focus=True)
            app_ok = bool(launch_res.get("ok"))
            ledger = [
                {"step_id": "S1", "required_outcome": f"Open or focus {target_app}", "tool": "application_launch", "status": "COMPLETE" if app_ok else "FAILED", "verified": app_ok},
            ]
            # If question asks about RAM/CPU/GPU/VRAM/storage/battery, ground directly with live diagnostics!
            if re.search(r"\b(?:ram|memory|cpu|gpu|vram|storage|disk|battery)\b", question_part):
                from registry.system_diagnostics import tool_windows_diagnostics
                diag = tool_windows_diagnostics("system_info")
                diag_ok = bool(diag.get("ok"))
                ledger.append({"step_id": "S2", "required_outcome": "Retrieve live hardware telemetry", "tool": "windows_diagnostics(system_info)", "status": "COMPLETE" if diag_ok else "FAILED", "verified": diag_ok})
                parts = []
                if app_ok:
                    parts.append(f"{launch_res.get('app', target_app)} is open (HWND {launch_res.get('hwnd')}).")
                else:
                    parts.append(f"Failed to open {target_app}: {launch_res.get('error', 'unknown error')}.")
                if diag_ok:
                    parts.append(
                        f"Live telemetry: RAM {diag.get('ram_used_gb')}/{diag.get('ram_total_gb')} GiB "
                        f"({diag.get('ram_percent')}% used, {diag.get('ram_available_gb')} GiB free), "
                        f"CPU {diag.get('cpu_percent')}%."
                    )
                    ledger.append({"step_id": "S3", "required_outcome": "Report actual requested values", "tool": "synthesis", "status": "COMPLETE", "verified": True})
                both_ok = app_ok and diag_ok
                return {
                    "ok": both_ok,
                    "intent": "APP_OPEN_AND_TELEMETRY",
                    "task_state": "COMPLETE" if both_ok else ("PARTIAL" if (app_ok or diag_ok) else "FAILED"),
                    "ledger": ledger,
                    "action_result": {"launch": launch_res, "diagnostics": diag},
                    "reply": " ".join(parts),
                    "duration_seconds": round(time.time() - t0, 2),
                }
            if not app_ok:
                return {
                    "ok": False,
                    "intent": "APP_OPEN_AND_OBSERVE",
                    "task_state": "FAILED",
                    "ledger": ledger,
                    "action_result": launch_res,
                    "reply": launch_res.get("error") or f"Could not open {target_app}.",
                }
            time.sleep(1.5)
            from core.desktop_observer import observe_desktop
            obs = observe_desktop(
                question=f"I just opened {launch_res['app']}. Tell me: {question_part}",
                allow_screenshot=allow_desktop_observation,
            )
            obs_ok = bool(obs.get("ok"))
            ledger.append({"step_id": "S2", "required_outcome": question_part, "tool": "desktop_observe", "status": "COMPLETE" if obs_ok else "FAILED", "verified": obs_ok})
            reply = obs.get("observation") or launch_res.get("message")
            return {
                "ok": app_ok and obs_ok,
                "intent": "APP_OPEN_AND_OBSERVE",
                "task_state": "COMPLETE" if (app_ok and obs_ok) else "PARTIAL",
                "ledger": ledger,
                "action_result": {"launch": launch_res, "observation": obs},
                "reply": reply,
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 7.6. General-Purpose Adaptive Compound Planning (v7.0 — must run before single-app launch!)
        from core.agent_executor import build_general_plan, plan_and_execute_objective
        _compound_plan = build_general_plan(cleaned)
        if len(_compound_plan) >= 2:
            from core.llm_client import opensky_local_request
            exec_res = plan_and_execute_objective(cleaned, cancel_event=opensky_local_request.get())
            return {
                "ok": bool(exec_res.get("ok")),
                "intent": "ADAPTIVE_COMPOUND_PLAN",
                "task_state": exec_res.get("task_state", "PARTIAL"),
                "task_id": exec_res.get("task_id"),
                "ledger": exec_res.get("ledger"),
                "action_result": exec_res,
                "reply": (
                    f"Completed {exec_res.get('completed_steps', 0)}/{exec_res.get('total_steps', 0)} steps "
                    f"({exec_res.get('task_state')})."
                ),
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 8. Simple App Launch ("open chrome", "open a new calculator window", "open spotify if installed")
        m_open_new = re.match(r"^(?:open|launch|start)\s+a\s+new\s+(.+?)(?:\s+window)?$", lower)
        if m_open_new:
            target = m_open_new.group(1).strip()
            res = app_registry.open_application(target, reuse_existing=False, new_instance=True)
            return {
                "ok": bool(res.get("ok")),
                "intent": "APP_OPEN_NEW",
                "task_state": "COMPLETE" if res.get("ok") else "FAILED",
                "action_result": res,
                "reply": res.get("message") or res.get("error"),
                "duration_seconds": round(time.time() - t0, 2),
            }

        m_open = re.match(r"^(?:open|launch|start)\s+(?:my\s+)?(.+?)(?:\s+if\s+installed)?$", lower)
        if m_open:
            target = m_open.group(1).strip()
            # Check if it's a known folder first via canonical Explorer manager (reuses window, tracks HWND)
            if explorer_manager.is_folder_alias(target):
                f_res = explorer_manager.open_folder(target, reuse_existing=True, focus=True)
                return {
                    "ok": bool(f_res.get("ok")),
                    "intent": "FOLDER_OPEN",
                    "task_state": "COMPLETE" if f_res.get("ok") else "FAILED",
                    "action_result": f_res,
                    "reply": f_res.get("message") or f_res.get("error"),
                    "duration_seconds": round(time.time() - t0, 2),
                }
            res = app_registry.open_application(target)
            if res.get("ok"):
                working_context.record_app(res.get("app_id", target), res.get("app", target), res.get("hwnd"))
                return {
                    "ok": True,
                    "intent": "APP_OPEN",
                    "task_state": "Verified",
                    "action_result": res,
                    "reply": res.get("message"),
                    "duration_seconds": round(time.time() - t0, 2),
                }
            return {
                "ok": False,
                "intent": "APP_OPEN",
                "task_state": "Failed" if res.get("status") != "NOT_REGISTERED" else "Awaiting approval",
                "action_result": res,
                "reply": res.get("error") or f"{target} is not installed or registered.",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 9. Switch / Focus Application ("switch to chrome", "focus vscode")
        m_switch = re.match(r"^(?:switch\s+to|focus|bring\s+up)\s+(.+)$", lower)
        if m_switch:
            target = m_switch.group(1).strip()
            res = app_registry.focus_application(target)
            return {
                "ok": res.get("ok", False),
                "intent": "APP_SWITCH",
                "task_state": "Verified" if res.get("ok") else "Failed",
                "action_result": res,
                "reply": res.get("message") or res.get("error"),
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 10. Close named Folder or Application ("close downloads", "close chrome", "close calculator")
        m_close = re.match(r"^(?:close|quit|exit)\s+(?:the\s+)?(.+)$", lower)
        if m_close:
            target = m_close.group(1).strip()
            if explorer_manager.is_folder_alias(target):
                res = explorer_manager.close_folder(target)
                return {
                    "ok": bool(res.get("ok")),
                    "intent": "FOLDER_CLOSE",
                    "task_state": "COMPLETE" if res.get("ok") else "FAILED",
                    "action_result": res,
                    "reply": res.get("message") or res.get("error"),
                    "duration_seconds": round(time.time() - t0, 2),
                }
            res = app_registry.close_application(target)
            return {
                "ok": res.get("ok", False),
                "intent": "APP_CLOSE",
                "task_state": "COMPLETE" if res.get("ok") else "FAILED",
                "action_result": res,
                "reply": res.get("message") or res.get("error"),
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 11. Weather information
        if re.search(r"\b(?:weather|temperature|forecast)\b", lower):
            from core.weather_service import get_weather
            w = get_weather()
            if w.get("ok"):
                reply = (
                    f"Weather in {w.get('location', 'your area')}: {w.get('condition', 'clear')}, "
                    f"{w.get('temperature_c', '--')} degrees Celsius, feels like {w.get('feels_like_c', '--')}."
                )
            else:
                reply = w.get("error") or "Live weather is currently unavailable."
            return {
                "ok": w.get("ok", False),
                "intent": "WEATHER_INFO",
                "task_state": "Verified" if w.get("ok") else "Failed",
                "action_result": w,
                "reply": reply,
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 11.5. Active local model discovery & largest-file discovery
        if re.search(r"\b(?:which|what)\s+(?:local\s+)?(?:ai\s+)?models?\s+(?:are|is)\s+(?:currently\s+)?(?:loaded|running|active)\b|\bactive\s+(?:local\s+)?(?:ai\s+)?models?\b", lower):
            from registry.system_diagnostics import tool_windows_diagnostics
            md = tool_windows_diagnostics(diagnostic_type="active_models")
            ollama_loaded = md.get("ollama_loaded_models") or []
            names = [m.get("name") or str(m) for m in ollama_loaded]
            reply = (
                f"Ollama reachable: {md.get('ollama_reachable')}. "
                f"Loaded Ollama models: {', '.join(names) if names else 'none'}. "
                f"Bonsai server online: {md.get('bonsai_online')}. "
                f"Lifecycle state: {md.get('lifecycle_state')}."
            )
            return {
                "ok": bool(md.get("ok")),
                "intent": "ACTIVE_MODELS",
                "task_state": "COMPLETE" if md.get("ok") else "FAILED",
                "action_result": md,
                "reply": reply,
                "duration_seconds": round(time.time() - t0, 2),
            }

        if re.search(r"\blargest\s+files?\b", lower):
            from registry.native_tools import tool_find_largest_files
            lf = tool_find_largest_files(limit=10)
            items = lf.get("files") or []
            lines = [f"{i}. {f['path']} ({f['size_mb']} MB)" for i, f in enumerate(items[:10], 1)]
            reply = (
                f"Largest files in authorized scope ({', '.join(lf.get('scopes', []))}):\n" + "\n".join(lines)
                if lines else (lf.get("error") or "No files found in authorized scope.")
            )
            return {
                "ok": bool(lf.get("ok")),
                "intent": "LARGEST_FILES",
                "task_state": "COMPLETE" if lf.get("ok") else "FAILED",
                "action_result": lf,
                "reply": reply,
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 12. System & Hardware Diagnostics (battery health, storage, CPU/RAM/GPU telemetry)
        if re.search(r"\b(?:battery|power\s+health|charge\s+capacity|cycle\s+count|running\s+slowly|slow\s+laptop|cpu\s+usage|ram\s+usage|vram|gpu\s+usage|storage|disk\s+space|ssd|system\s+diagnostics|hardware\s+status|thermal|temperature)\b", lower):
            from registry.system_diagnostics import tool_windows_diagnostics
            from core.model_lifecycle import ModelLifecycleController
            if re.search(r"\b(?:battery|power\s+health|charge\s+capacity|cycle\s+count)\b", lower):
                diag = tool_windows_diagnostics(diagnostic_type="battery")
                if diag.get("ok"):
                    hp = diag.get("health_percent")
                    cp = diag.get("charge_percent")
                    dc = diag.get("design_capacity_mwh")
                    fc = diag.get("full_charge_capacity_mwh")
                    dc_wh = diag.get("design_capacity_wh")
                    fc_wh = diag.get("full_charge_capacity_wh")
                    cc = diag.get("cycle_count")
                    parts = []
                    if hp is not None:
                        parts.append(f"Battery health is {hp}% (degradation {diag.get('degradation_percent', round(100 - hp, 2))}%)")
                    else:
                        parts.append("Battery health percentage is unavailable from firmware telemetry")
                    if dc is not None and fc is not None:
                        parts.append(f"full charge capacity {fc} mWh ({fc_wh} Wh) vs design capacity {dc} mWh ({dc_wh} Wh)")
                    if cp is not None:
                        parts.append(f"current charge is {cp}% ({'plugged in' if diag.get('plugged_in') else 'on battery'})")
                    if cc is not None:
                        parts.append(f"cycle count {cc}")
                    reply = ", ".join(parts) + "."
                else:
                    reply = diag.get("error") or "Battery telemetry is unavailable on this system."
                return {
                    "ok": bool(diag.get("ok")),
                    "intent": "BATTERY_HEALTH",
                    "task_state": "COMPLETE" if diag.get("ok") else "FAILED",
                    "action_result": diag,
                    "reply": reply,
                    "duration_seconds": round(time.time() - t0, 2),
                }
            if re.search(r"\b(?:storage|disk\s+space|ssd)\b", lower):
                diag = tool_windows_diagnostics(diagnostic_type="storage")
                drives = diag.get("drives") or []
                summary = ", ".join(f"{d['mount']} {d['free_gb']} GB free of {d['total_gb']} GB ({d['percent_used']}% used)" for d in drives)
                return {
                    "ok": bool(diag.get("ok")),
                    "intent": "STORAGE_STATUS",
                    "task_state": "Verified" if diag.get("ok") else "Failed",
                    "action_result": diag,
                    "reply": f"Storage status: {summary}." if summary else "No storage drives reported.",
                    "duration_seconds": round(time.time() - t0, 2),
                }
            diag = tool_windows_diagnostics(diagnostic_type="system_info")
            vram = diag.get("vram") or {}
            mem_pct = diag.get("ram_percent") if diag.get("ram_percent") is not None else "unknown"
            cpu_pct = diag.get("cpu_percent") if diag.get("cpu_percent") is not None else "unknown"
            v_used = vram.get("used_mib")
            v_free = vram.get("free_mib")
            v_tot = vram.get("total_mib")
            v_util = vram.get("utilization_percent")
            v_temp = vram.get("temperature_c")
            reply = (
                f"Live telemetry: CPU {cpu_pct}%, RAM {diag.get('ram_used_gb')}/{diag.get('ram_total_gb')} GiB "
                f"({mem_pct}% used, {diag.get('ram_available_gb')} GiB available), "
                f"GPU {diag.get('gpu')} VRAM used {v_used} MiB / free {v_free} MiB / total {v_tot} MiB "
                f"(util {v_util}%, temp {v_temp}°C, sampled {vram.get('sampled_at')})."
            )
            return {
                "ok": True,
                "intent": "SYSTEM_DIAGNOSTICS",
                "task_state": "COMPLETE",
                "action_result": {"diagnostics": diag, "vram": vram},
                "reply": reply,
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 13. Explicit Memory Store ("remember ...")
        m_remember = re.match(r"^remember\s+(?:that\s+)?(.+)$", cleaned, re.IGNORECASE)
        if m_remember:
            note = m_remember.group(1).strip()
            store_res = memory_adapter.store(
                title=f"Voice Note: {note[:48]}",
                content=note,
                category="02_PROJECT_KNOWLEDGE",
                project="operation_jarvis",
                importance="normal",
            )
            ok = bool(store_res.get("ok"))
            return {
                "ok": ok,
                "intent": "MEMORY_STORE",
                "task_state": "Verified" if ok else "Failed",
                "action_result": store_res,
                "reply": "Saved to local JARVIS memory." if ok else f"Could not save memory: {store_res.get('error')}",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 14. Autonomous multi-step file/code/task execution (pure-Python classifier, no FastAPI import!)
        from core.objective_classifier import is_action_objective
        if is_action_objective(cleaned):
            from core.orchestrator import orchestrator
            task = orchestrator.execute_objective(cleaned)
            return {
                "ok": task.status.value == "COMPLETED",
                "intent": "AUTONOMOUS_TASK",
                "task_state": task.status.value,
                "task_id": task.task_id,
                "reply": task.final_outcome or f"Task {task.task_id} is {task.status.value}.",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 15. General Conversation + Read-Only Memory Context (Qwen default, Bonsai if selected)
        memories: List[Dict[str, Any]] = []
        try:
            memories = memory_adapter.search(cleaned, limit=3)
        except Exception:
            pass
        mem_context = "\n".join(f"- [{m.get('id')}]: {m.get('snippet')}" for m in memories) if memories else "None"
        sys_prompt = (
            "You are JARVIS, a concise, accurate, local-first AI workstation assistant on Windows 11.\n"
            "Answer clearly in 1-3 natural spoken sentences without markdown clutter, filler, or hidden reasoning.\n"
            "Capabilities available: local Qwen 3.5 9B & Bonsai 2-27B reasoning, Faster-Whisper voice input, "
            "Kokoro TTS speech output, SQLite FTS5 memory, Windows application control, and OpenSky desktop observation.\n"
            f"Relevant personal memories:\n{mem_context}"
        )
        res = llm_client.chat(
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": cleaned},
            ],
            model=model_override,
            num_predict=256,
            think=False,
        )
        return {
            "ok": True,
            "intent": "CONVERSATION",
            "task_state": "Verified",
            "sources": [m.get("id") for m in memories],
            "model": res.get("model", model_override or "qwen3.5:9b"),
            "reply": res["content"],
            "duration_seconds": round(time.time() - t0, 2),
        }


intent_router = IntentRouter()
