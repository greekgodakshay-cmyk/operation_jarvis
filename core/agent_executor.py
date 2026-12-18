"""
General-Purpose Adaptive Task Executor & Bounded Replanning (Omega Sovereign v7.0).

Executes structured multi-step plans across authorized JARVIS capabilities with:
- Explicit lifecycle states: PLANNED, AUTHORIZED, RUNNING, OBSERVED, VERIFIED,
  RETRYABLE_FAILURE, BLOCKED, PARTIAL, COMPLETE, CANCELLED.
- Evidence-driven failure classification and bounded recovery (never broadens permissions).
- Independent step continuation after unrelated failure.
- Cancellation support via threading.Event.
"""
from dataclasses import dataclass, field
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional
import uuid

from core.working_context import working_context


class TaskState:
    PLANNED = "PLANNED"
    AUTHORIZED = "AUTHORIZED"
    RUNNING = "RUNNING"
    OBSERVED = "OBSERVED"
    VERIFIED = "VERIFIED"
    RETRYABLE_FAILURE = "RETRYABLE_FAILURE"
    BLOCKED = "BLOCKED"
    PARTIAL = "PARTIAL"
    COMPLETE = "COMPLETE"
    CANCELLED = "CANCELLED"


def classify_failure(error_msg: str, result: Optional[Dict[str, Any]] = None) -> str:
    """Classifies tool failure into an evidence-based recovery class."""
    err = (error_msg or "").lower()
    st = str((result or {}).get("status") or "").upper()
    if st == "AUTHENTICATION_REQUIRED" or "sign-in" in err or "authentication required" in err:
        return "AUTH_REQUIRED"
    if "permission denied" in err or "sandbox boundary" in err or "policy" in err:
        return "POLICY_DENIED"
    if "no open file explorer window" in err or "window not found" in err:
        return "FOLDER_WINDOW_MISSING"
    if "no visible window" in err or "window_handle_unavailable" in err:
        return "WINDOW_HANDLE_MISSING"
    if "timed out" in err or "timeout" in err:
        return "TIMEOUT"
    if "connection refused" in err or "offline" in err:
        return "DEPENDENCY_OFFLINE"
    if "not installed" in err or "not registered" in err:
        return "CAPABILITY_UNAVAILABLE"
    return "GENERAL_FAILURE"


@dataclass
class PlannedStep:
    step_id: str
    outcome: str
    tool_name: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    depends_on: List[str] = field(default_factory=list)
    max_retries: int = 1
    state: str = TaskState.PLANNED
    attempts: int = 0
    observed: Any = None
    error: Optional[str] = None
    recovery_note: Optional[str] = None
    duration_ms: float = 0.0
    recovery_fn: Optional[Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]] = None


class AdaptiveExecutor:
    """Runs bounded, cancellable, evidence-driven multi-step plans."""

    def execute_plan(
        self,
        objective: str,
        steps: List[PlannedStep],
        runner: Callable[[str, Dict[str, Any]], Dict[str, Any]],
        max_elapsed_sec: float = 60.0,
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, Any]:
        task_id = f"task-{uuid.uuid4().hex[:8]}"
        t0 = time.monotonic()
        step_map: Dict[str, PlannedStep] = {s.step_id: s for s in steps}
        completed_ids = set()
        blocked_any = False

        for step in steps:
            if cancel_event and cancel_event.is_set():
                step.state = TaskState.CANCELLED
                continue
            if (time.monotonic() - t0) > max_elapsed_sec:
                step.state = TaskState.BLOCKED
                step.error = f"Elapsed task budget ({max_elapsed_sec}s) exceeded."
                blocked_any = True
                continue
            # Check dependencies
            unmet = [d for d in step.depends_on if d not in completed_ids]
            if unmet:
                step.state = TaskState.BLOCKED
                step.error = f"Dependency not satisfied: {', '.join(unmet)}"
                blocked_any = True
                continue

            step.state = TaskState.RUNNING
            st_t0 = time.monotonic()
            last_res: Optional[Dict[str, Any]] = None
            cur_args = dict(step.arguments)

            while step.attempts <= step.max_retries:
                if cancel_event and cancel_event.is_set():
                    step.state = TaskState.CANCELLED
                    break
                step.attempts += 1
                try:
                    res = runner(step.tool_name, cur_args)
                    last_res = res if isinstance(res, dict) else {"ok": bool(res), "output": res}
                except Exception as exc:
                    last_res = {"ok": False, "error": str(exc)}

                if last_res.get("ok"):
                    step.observed = last_res
                    step.state = TaskState.VERIFIED
                    step.error = None
                    completed_ids.add(step.step_id)
                    break

                # Evidence-driven failure classification
                fclass = classify_failure(str(last_res.get("error") or ""), last_res)
                if fclass in ("POLICY_DENIED", "AUTH_REQUIRED", "CAPABILITY_UNAVAILABLE"):
                    # Never retry or broaden permissions for policy/auth/missing-app blockers
                    step.observed = last_res
                    step.error = str(last_res.get("error") or fclass)
                    step.state = TaskState.BLOCKED
                    blocked_any = True
                    break

                if step.attempts <= step.max_retries and step.recovery_fn is not None:
                    alt_args = step.recovery_fn({"failure_class": fclass, "result": last_res, "args": cur_args})
                    if alt_args is not None and alt_args != cur_args:
                        step.state = TaskState.RETRYABLE_FAILURE
                        step.recovery_note = f"Adapted after {fclass}"
                        cur_args = alt_args
                        continue

                # Non-recoverable or no changed recovery hypothesis -> stop retrying blindly
                step.observed = last_res
                step.error = str(last_res.get("error") or fclass)
                step.state = TaskState.RETRYABLE_FAILURE if fclass in ("TIMEOUT", "WINDOW_HANDLE_MISSING") else TaskState.BLOCKED
                break

            step.duration_ms = round((time.monotonic() - st_t0) * 1000.0, 1)

        if cancel_event and cancel_event.is_set():
            overall = TaskState.CANCELLED
        elif len(completed_ids) == len(steps) and steps:
            overall = TaskState.COMPLETE
        elif completed_ids:
            overall = TaskState.PARTIAL
        elif blocked_any:
            overall = TaskState.BLOCKED
        else:
            overall = TaskState.PARTIAL if any(s.state == TaskState.VERIFIED for s in steps) else TaskState.BLOCKED

        ledger = [
            {
                "step_id": s.step_id,
                "outcome": s.outcome,
                "tool": s.tool_name,
                "state": s.state,
                "verified": s.state == TaskState.VERIFIED,
                "attempts": s.attempts,
                "duration_ms": s.duration_ms,
                "recovery_note": s.recovery_note,
                "error": s.error,
            }
            for s in steps
        ]
        working_context.last_task_id = task_id
        return {
            "ok": overall == TaskState.COMPLETE,
            "task_id": task_id,
            "objective": objective,
            "task_state": overall,
            "completed_steps": len(completed_ids),
            "total_steps": len(steps),
            "duration_seconds": round(time.monotonic() - t0, 2),
            "ledger": ledger,
            "step_results": {s.step_id: s.observed for s in steps},
        }


def _extract_clauses(objective: str) -> List[str]:
    """Splits compound natural-language objectives into ordered action clauses."""
    raw = (objective or "").strip()
    if not raw:
        return []
    parts = re.split(
        r"\s*(?:,\s*then\s+|,\s*(?=(?:summarize|write|open|minimize|restore|close|search|check|identify|compare|classify|tell|list)\b)|;\s*|\bthen\b|\band\s+(?=(?:summarize|write|open|minimize|restore|close|search|check|identify|compare|classify|tell|list)\b))\s*",
        raw,
        flags=re.IGNORECASE,
    )
    return [p.strip(" .") for p in parts if p and p.strip(" .")]


def _run_registry_or_domain_tool(tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """Unified tool runner over Explorer, Gmail, Browser, Desktop, Memory, and CapabilityRegistry."""
    from core.explorer_manager import explorer_manager
    from registry.browser_adapter import browser_adapter
    from registry.capability_registry import capability_registry
    from registry.gmail_adapter import gmail_adapter
    from core.desktop_controller import desktop_controller

    if tool_name == "explorer_open":
        return explorer_manager.open_folder(args.get("folder", "Downloads"), reuse_existing=args.get("reuse_existing", True), new_window=args.get("new_window", False))
    if tool_name == "explorer_minimize":
        return explorer_manager.minimize_folder(args.get("folder"))
    if tool_name == "explorer_restore":
        return explorer_manager.restore_folder(args.get("folder"))
    if tool_name == "explorer_close":
        return explorer_manager.close_folder(args.get("folder"))
    if tool_name == "browser_search":
        res = browser_adapter.search_web_in_browser(query=args.get("query", ""), browser=args.get("browser"))
        if res.get("ok"):
            working_context.record_browser(res.get("browser_id", ""), res.get("app", ""), res.get("hwnd"), query=args.get("query"), url=res.get("url"))
        return res
    if tool_name == "gmail_search":
        return gmail_adapter.gmail_search(**{k: v for k, v in args.items() if k != "messages_override"}, messages_override=args.get("messages_override"))
    if tool_name == "gmail_find_reply":
        return gmail_adapter.gmail_find_reply(args.get("org_or_sender", ""), case_keywords=args.get("case_keywords"), messages_override=args.get("messages_override"))
    if tool_name == "gmail_sort":
        return gmail_adapter.gmail_sort(mode=args.get("mode", "quick"), limit=args.get("limit", 15), messages_override=args.get("messages_override"))
    if tool_name == "gmail_summarize":
        return gmail_adapter.gmail_summarize(limit=args.get("limit", 5), messages_override=args.get("messages_override"))
    if tool_name == "gmail_open_last":
        ref = working_context.last_email_ref
        if not ref or not ref.get("url"):
            return {"ok": False, "error": "No email URL available in working context to open."}
        return browser_adapter.open_url_in_browser(ref["url"], browser="chrome")
    if tool_name == "notepad_write":
        text = args.get("text") or working_context.last_result_text or "No summary text available."
        return desktop_controller.notepad_write_text(text, append=False, reuse_existing=True, new_document=True)
    if tool_name == "web_search_from_context":
        q = args.get("query")
        if not q and working_context.last_email_ref:
            q = working_context.last_email_ref.get("subject") or ""
        if not q:
            return {"ok": False, "error": "No topic found in context to search."}
        return browser_adapter.search_web_in_browser(query=q, browser=args.get("browser"))

    tr = capability_registry.execute_tool(tool_name, args, task_id=working_context.last_task_id or "adaptive", step_number=1)
    if tr.success:
        out = tr.output if isinstance(tr.output, dict) else {"ok": True, "output": tr.output}
        if "ok" not in out:
            out["ok"] = True
        return out
    return {"ok": False, "error": tr.error or "Tool execution failed."}


def build_general_plan(objective: str, messages_override: Optional[List[Dict[str, Any]]] = None) -> List[PlannedStep]:
    """
    Decomposes a compound or novel natural-language objective into composable PlannedSteps
    with dependencies and bounded recovery functions.
    """
    import re
    clauses = _extract_clauses(objective)
    steps: List[PlannedStep] = []
    idx = 0
    last_email_step_id: Optional[str] = None

    def _add(outcome: str, tool: str, args: Dict[str, Any], deps: Optional[List[str]] = None, recovery_fn=None) -> str:
        nonlocal idx
        idx += 1
        sid = f"s{idx}"
        steps.append(PlannedStep(
            step_id=sid,
            outcome=outcome,
            tool_name=tool,
            arguments=args,
            depends_on=list(deps or []),
            max_retries=1,
            recovery_fn=recovery_fn,
        ))
        return sid

    for clause in clauses:
        cl = clause.lower()

        # Explorer folder actions
        m_folder = re.search(r"\b(open|minimize|restore|bring\s+back|close)\s+(?:the\s+)?(downloads|documents|desktop|pictures|videos|music|this\s+pc|operation\s+jarvis)\b", cl)
        if m_folder:
            verb, fld = m_folder.group(1), m_folder.group(2)
            if "minimize" in verb:
                _add(f"Minimize {fld}", "explorer_minimize", {"folder": fld})
            elif "restore" in verb or "bring" in verb:
                _add(f"Restore {fld}", "explorer_restore", {"folder": fld},
                     recovery_fn=lambda ctx: {"folder": ctx["args"].get("folder")} if ctx.get("failure_class") == "FOLDER_WINDOW_MISSING" else None)
            elif "close" in verb:
                _add(f"Close {fld}", "explorer_close", {"folder": fld})
            else:
                _add(f"Open {fld}", "explorer_open", {"folder": fld})
            continue

        # Browser open / search
        m_br = re.search(r"\b(?:open|in)\s+(chrome|google\s+chrome|brave|edge|microsoft\s+edge|firefox)\b", cl)
        if m_br or re.search(r"\bsearch\s+(?:the\s+web|for|brave|chrome|edge)\b", cl):
            browser = m_br.group(1) if m_br else "chrome"
            m_q = re.search(r"(?:search(?:\s+for)?|look\s+up)\s+(.+?)(?:\s+in\s+(?:chrome|brave|edge|firefox))?$", cl)
            q = m_q.group(1).strip() if m_q else ""
            if "topic mentioned in" in cl or "from that email" in cl or not q:
                _add(f"Search {browser} from context", "web_search_from_context", {"browser": browser, "query": q}, deps=[last_email_step_id] if last_email_step_id else [])
            else:
                _add(f"Search '{q}' in {browser}", "browser_search", {"browser": browser, "query": q})
            continue

        # Gmail reply check
        m_rep = re.search(r"(?:whether\s+)?([a-z0-9._@\-]+)\s+replied|reply\s+from\s+([a-z0-9._@\-]+)", cl)
        if m_rep:
            org = (m_rep.group(1) or m_rep.group(2)).strip()
            last_email_step_id = _add(
                f"Check reply from {org}",
                "gmail_find_reply",
                {"org_or_sender": org, "messages_override": messages_override},
            )
            continue

        # Gmail search / retrieve / internship / deadlines (or contextual summarize/classify after an email step)
        if re.search(r"\b(?:gmail|emails?|messages?|inbox|internship|linkedin|unread)\b", cl) or (
            last_email_step_id and re.search(r"\b(?:summarize|classify|deadlines|action\s+items?)\b", cl)
        ):
            if "summarize" in cl or "deadlines" in cl or "action" in cl or "classify" in cl or "sort" in cl:
                mode = "deep" if ("deep" in cl or "deadlines" in cl or "action" in cl or "opportunities" in cl) else "quick"
                if "summarize" in cl and not last_email_step_id:
                    last_email_step_id = _add("Retrieve and summarize recent emails", "gmail_summarize", {"limit": 10, "messages_override": messages_override})
                else:
                    last_email_step_id = _add(f"Analyze emails ({mode} sort)", "gmail_sort", {"mode": mode, "limit": 15, "messages_override": messages_override}, deps=[last_email_step_id] if last_email_step_id else [])
            elif "internship" in cl:
                last_email_step_id = _add("Search internship emails", "gmail_search", {"keywords": "internship", "limit": 10, "messages_override": messages_override})
            elif "linkedin" in cl:
                last_email_step_id = _add("Search LinkedIn emails", "gmail_find_reply", {"org_or_sender": "linkedin", "messages_override": messages_override})
            elif "unread" in cl:
                last_email_step_id = _add("List unread emails", "gmail_search", {"unread_only": True, "inbox_only": True, "limit": 10, "messages_override": messages_override})
            else:
                last_email_step_id = _add("Retrieve recent emails", "gmail_search", {"inbox_only": True, "limit": 10, "messages_override": messages_override})
            continue

        # Open relevant email
        if re.search(r"\bopen\s+(?:the\s+)?(?:relevant\s+|that\s+)?(?:message|email)\b", cl):
            _add("Open relevant email", "gmail_open_last", {}, deps=[last_email_step_id] if last_email_step_id else [])
            continue

        # Notepad write / checklist / report
        if re.search(r"\b(?:write|save|put)\b.*\bnotepad\b", cl):
            _add("Write report in Notepad", "notepad_write", {}, deps=[last_email_step_id] if last_email_step_id else [])
            continue

        # Project status / memory retrieval
        if re.search(r"\b(?:project\s+status|memory|memories)\b", cl):
            _add("Retrieve project status from memory", "memory_search", {"query": clause, "limit": 4})
            continue

    return steps


def plan_and_execute_objective(
    objective: str,
    messages_override: Optional[List[Dict[str, Any]]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """Builds a reusable multi-step plan and executes it through AdaptiveExecutor."""
    steps = build_general_plan(objective, messages_override=messages_override)
    if not steps:
        return {"ok": False, "task_state": TaskState.BLOCKED, "error": "Could not decompose objective into authorized steps."}
    res = adaptive_executor.execute_plan(
        objective=objective,
        steps=steps,
        runner=_run_registry_or_domain_tool,
        cancel_event=cancel_event,
    )
    return res


adaptive_executor = AdaptiveExecutor()
