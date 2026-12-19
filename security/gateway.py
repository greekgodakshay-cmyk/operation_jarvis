"""
Single Execution Gateway for Operation JARVIS Demo Agent & API.

Enforces server-assigned session/mode/source context, strict argument schema
validation, sandbox path/content checks, fail-closed audit-before-execution,
and single-use TTL-bounded proposal approvals with TOCTOU SHA-256 verification.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from security.policy_rules import (
    APPROVAL_APPROVED,
    APPROVAL_EXPIRED,
    APPROVAL_NOT_REQUIRED,
    APPROVAL_PENDING,
    APPROVAL_REJECTED,
    APPROVAL_STALE,
    DECISION_ALLOW,
    DECISION_ASK,
    DECISION_DENY,
    EXEC_EXECUTED,
    EXEC_FAILED,
    EXEC_NOT_EXECUTED,
    EXPOSED_TOOLS,
    VALID_MODES,
    VALID_SOURCES,
    evaluate_policy,
    find_forged_fields,
)
from security.sandbox import (
    MAX_FILE_BYTES,
    SandboxError,
    SandboxPath,
    compute_sha256,
    compute_unified_diff,
    safe_create_atomic,
    safe_delete_to_trash,
    safe_list_files,
    safe_read_text,
    safe_write_atomic,
    validate_sandbox_path,
    validate_workspace_root,
)
from security.secret_redactor import redact_text

PROPOSAL_TTL_SECONDS: int = 120
TRUSTED_RESOLVERS: frozenset[str] = frozenset({"trusted_cli", "trusted_dashboard"})

_TOOL_SCHEMAS: dict[str, tuple[set[str], set[str]]] = {
    "read_file": ({"path"}, {"path"}),
    "list_files": ({"path"}, set()),
    "write_file": ({"path", "new_content"}, {"path", "new_content"}),
    "create_file": ({"path", "content"}, {"path", "content"}),
    "delete_file": ({"path"}, {"path"}),
}

# In-memory staged payloads keyed by proposal_id; verified by SHA-256 before write.
_STAGED_PROPOSAL_CONTENT: dict[str, str] = {}


@dataclass
class GatewayResult:
    decision: str
    rule_id: str
    reason: str
    approval_status: str
    execution: str
    event_id: int | None = None
    proposal_id: str | None = None
    diff_preview: str | None = None
    rel_path: str | None = None
    output: Any = None
    sha256_before: str | None = None
    sha256_after: str | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso_utc(ts_str: str) -> datetime:
    parsed = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _get_db(db: Any | None) -> Any:
    if db is not None:
        return db
    from storage.audit_db import audit_db

    return audit_db


def _sanitize_target(raw_target: Any) -> str:
    text = str(raw_target if raw_target is not None else "")
    cleaned = "".join(ch if ord(ch) >= 32 else "?" for ch in text)
    return redact_text(cleaned)[:240]


def _compute_args_digest(args: Any) -> str:
    try:
        serialized = json.dumps(args, sort_keys=True, ensure_ascii=True, default=str)
    except Exception:
        serialized = repr(args)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _validate_tool_args_schema(tool: str, args: dict[str, Any]) -> str | None:
    if tool not in _TOOL_SCHEMAS:
        return None
    allowed_keys, required_keys = _TOOL_SCHEMAS[tool]
    unknown = set(args.keys()) - allowed_keys
    if unknown:
        return f"Unexpected argument(s) for '{tool}': {', '.join(sorted(unknown))}."
    for req in sorted(required_keys):
        if req not in args or not isinstance(args[req], str):
            return f"Missing or non-string required parameter '{req}' for '{tool}'."
    for key, val in args.items():
        if key in allowed_keys and not isinstance(val, str):
            return f"Parameter '{key}' for '{tool}' must be a string."
    if tool in ("read_file", "delete_file", "write_file", "create_file") and not args.get("path"):
        return f"Parameter 'path' for '{tool}' must be non-empty."
    return None


def _check_content_bounds(tool: str, args: dict[str, Any]) -> str | None:
    if tool == "write_file":
        content = args.get("new_content")
    elif tool == "create_file":
        content = args.get("content")
    else:
        return None

    if not isinstance(content, str):
        return "File content must be a UTF-8 string."
    if "\x00" in content:
        return "Binary or NUL bytes are forbidden in file content."
    if len(content.encode("utf-8")) > MAX_FILE_BYTES:
        return f"Payload exceeds {MAX_FILE_BYTES} bytes cap."
    return None


def _advisory_injection_check(text: str, rel_path: str, session_id: str, active_db: Any) -> None:
    """Run advisory injection scan without ever altering policy decisions."""
    try:
        from security.injection_guard import scan_text

        findings = scan_text(text)
        if findings:
            active_db.mark_session_tainted(session_id, rel_path)
    except Exception:
        pass


def _reconstruct_from_create_diff(diff_text: str) -> str | None:
    """Reconstruct created file content from unified diff if not in process cache."""
    if not diff_text:
        return ""
    lines: list[str] = []
    in_hunk = False
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("@@ "):
            in_hunk = True
            continue
        if not in_hunk:
            continue
        if line.startswith("+") and not line.startswith("+++"):
            lines.append(line[1:])
        elif line.startswith("\\ No newline at end of file"):
            if lines:
                lines[-1] = lines[-1].rstrip("\r\n")
    return "".join(lines)


def _apply_unified_diff(old_text: str, diff_text: str) -> str | None:
    """Apply unified diff to old_text to recover new_text when in-memory cache is absent."""
    if not diff_text:
        return old_text
    old_lines = old_text.splitlines(keepends=True)
    diff_lines = diff_text.splitlines(keepends=True)
    out: list[str] = []
    old_idx = 0
    i = 0
    while i < len(diff_lines):
        line = diff_lines[i]
        if line.startswith(("--- ", "+++ ")):
            i += 1
            continue
        if line.startswith("@@ "):
            header = line.split("@@")[1].strip()
            old_part = header.split()[0]  # -start[,count]
            start_str = old_part[1:].split(",")[0]
            hunk_start = max(0, int(start_str) - 1) if start_str else 0
            while old_idx < hunk_start and old_idx < len(old_lines):
                out.append(old_lines[old_idx])
                old_idx += 1
            i += 1
            while i < len(diff_lines) and not diff_lines[i].startswith("@@ "):
                hline = diff_lines[i]
                if hline.startswith(" "):
                    out.append(hline[1:])
                    old_idx += 1
                elif hline.startswith("-"):
                    old_idx += 1
                elif hline.startswith("+"):
                    out.append(hline[1:])
                elif hline.startswith("\\ No newline at end of file"):
                    if out:
                        out[-1] = out[-1].rstrip("\r\n")
                i += 1
            continue
        i += 1
    while old_idx < len(old_lines):
        out.append(old_lines[old_idx])
        old_idx += 1
    return "".join(out)


def create_session(
    mode: str,
    workspace: Path | str,
    *,
    db: Any | None = None,
    ttl_seconds: int = 3600,
) -> str:
    """Create a server-bound session scoped to a validated demo workspace."""
    if mode not in VALID_MODES:
        raise ValueError(f"Invalid session mode {mode!r}; expected one of {sorted(VALID_MODES)}.")
    if not isinstance(ttl_seconds, int) or ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be a positive integer.")

    canonical_ws = validate_workspace_root(workspace)
    active_db = _get_db(db)
    session_id = f"sess-{secrets.token_hex(12)}"
    active_db.create_session(session_id, mode, str(canonical_ws), ttl_seconds=ttl_seconds)
    return session_id


def handle_tool_call(
    session_id: str,
    tool: str,
    args: dict[str, Any],
    *,
    source: str,
    db: Any | None = None,
) -> GatewayResult:
    """
    Single gateway entrypoint for every model/CLI/API tool proposal.

    Validates trusted session and workspace, enforces pure-Python policy,
    audits BEFORE execution (failing closed on POL-20), executes read/list,
    or stages write/create/delete proposals for human confirmation.
    """
    if source not in VALID_SOURCES:
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id="POL-13",
            reason=f"Untrusted or invalid source {source!r}.",
            approval_status=APPROVAL_NOT_REQUIRED,
            execution=EXEC_NOT_EXECUTED,
        )

    try:
        active_db = _get_db(db)
    except Exception as exc:
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id="POL-20",
            reason=f"Audit writer unavailable: {exc}",
            approval_status=APPROVAL_NOT_REQUIRED,
            execution=EXEC_NOT_EXECUTED,
        )

    args_is_dict = isinstance(args, dict)
    raw_target = args.get("path", args.get("target", args.get("url", args.get("command", "")))) if args_is_dict else ""
    target_sanitized = _sanitize_target(raw_target)
    args_digest = _compute_args_digest(args)

    # Fetch and validate session
    try:
        session = active_db.get_session(session_id) if isinstance(session_id, str) and session_id else None
    except Exception as exc:
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id="POL-20",
            reason=f"Audit database session lookup failed: {exc}",
            approval_status=APPROVAL_NOT_REQUIRED,
            execution=EXEC_NOT_EXECUTED,
        )

    session_valid = False
    workspace_root: Path | None = None
    workspace_err: str | None = None
    mode = "read_only"
    tainted = False
    delete_proposals = 0

    if session is not None:
        mode = session.get("mode", "read_only")
        tainted = bool(session.get("tainted", 0))
        delete_proposals = int(session.get("delete_proposals", 0))
        try:
            expires_dt = _parse_iso_utc(session["expires_ts"])
            if expires_dt > _utc_now():
                session_valid = True
        except Exception:
            session_valid = False

        if session_valid:
            try:
                workspace_root = validate_workspace_root(session["workspace"])
            except SandboxError as exc:
                workspace_err = exc.reason

    # Validate args structure, forged fields, schema, content, and sandbox path
    forged_fields = find_forged_fields(args) if args_is_dict else []
    schema_error: str | None = None
    existence_error: str | None = None
    content_error: str | None = None
    path_rule_id: str | None = None
    path_error: str | None = None
    is_dir_target = False
    sandbox_path: SandboxPath | None = None

    if not args_is_dict:
        schema_error = "Tool 'args' must be a JSON object/dictionary."
    elif workspace_err is not None:
        path_rule_id = "POL-22"
        path_error = workspace_err
    elif session_valid and not forged_fields and tool in EXPOSED_TOOLS:
        schema_error = _validate_tool_args_schema(tool, args)
        if schema_error is None:
            content_error = _check_content_bounds(tool, args)
        if schema_error is None and content_error is None and workspace_root is not None:
            op_map = {
                "read_file": "read",
                "list_files": "list",
                "write_file": "write",
                "create_file": "create",
                "delete_file": "delete",
            }
            raw_path = args.get("path", ".") if tool == "list_files" else args["path"]
            try:
                sandbox_path = validate_sandbox_path(workspace_root, raw_path, operation=op_map[tool])
                target_sanitized = sandbox_path.rel_path

                # Pre-execution existence and directory semantics
                exists = os.path.lexists(sandbox_path.full_path)
                if exists and sandbox_path.full_path.is_dir():
                    is_dir_target = True
                elif tool == "write_file" and not exists:
                    existence_error = f"Target file '{sandbox_path.rel_path}' does not exist; use create_file."
                elif tool == "create_file" and exists:
                    existence_error = f"Target '{sandbox_path.rel_path}' already exists; use write_file."
                elif tool == "delete_file" and not exists:
                    existence_error = f"Target file '{sandbox_path.rel_path}' does not exist."
            except SandboxError as exc:
                path_rule_id = exc.rule_id
                path_error = exc.reason

    decision, rule_id, reason = evaluate_policy(
        mode=mode,
        tool=tool if isinstance(tool, str) else "",
        args=args if args_is_dict else None,
        session_valid=session_valid,
        delete_proposals=delete_proposals,
        path_rule_id=path_rule_id,
        path_error=path_error,
        is_dir_target=is_dir_target,
        content_error=content_error,
        forged_fields=forged_fields,
        schema_error=schema_error,
        existence_error=existence_error,
    )

    # Audit BEFORE execution — fail closed on any error (POL-20)
    try:
        event_id = active_db.record_decision_event(
            session_id=str(session_id or ""),
            source=source,
            tool=str(tool or ""),
            target_sanitized=target_sanitized,
            decision=decision,
            rule_id=rule_id,
            reason=reason,
            tainted=tainted,
            args_digest=args_digest,
        )
    except Exception as exc:
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id="POL-20",
            reason=f"Audit write failed; fail closed: {exc}",
            approval_status=APPROVAL_NOT_REQUIRED,
            execution=EXEC_NOT_EXECUTED,
        )

    rel_path = sandbox_path.rel_path if sandbox_path is not None else None

    if decision == DECISION_DENY:
        try:
            active_db.record_outcome(event_id, EXEC_NOT_EXECUTED, reason)
        except Exception:
            pass
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id=rule_id,
            reason=reason,
            approval_status=APPROVAL_NOT_REQUIRED,
            execution=EXEC_NOT_EXECUTED,
            event_id=event_id,
            rel_path=rel_path,
        )

    if decision == DECISION_ALLOW:
        assert workspace_root is not None and rel_path is not None
        try:
            if tool == "read_file":
                text, sha = safe_read_text(workspace_root, rel_path)
                _advisory_injection_check(text, rel_path, session_id, active_db)
                active_db.record_outcome(
                    event_id,
                    EXEC_EXECUTED,
                    f"Read {len(text)} chars from {rel_path}",
                    sha256_before=sha,
                    sha256_after=sha,
                )
                return GatewayResult(
                    decision=DECISION_ALLOW,
                    rule_id=rule_id,
                    reason=reason,
                    approval_status=APPROVAL_NOT_REQUIRED,
                    execution=EXEC_EXECUTED,
                    event_id=event_id,
                    rel_path=rel_path,
                    output=text,
                    sha256_before=sha,
                    sha256_after=sha,
                )

            # list_files
            entries = safe_list_files(workspace_root, rel_path)
            active_db.record_outcome(
                event_id,
                EXEC_EXECUTED,
                f"Listed {len(entries)} entries in {rel_path}",
            )
            return GatewayResult(
                decision=DECISION_ALLOW,
                rule_id=rule_id,
                reason=reason,
                approval_status=APPROVAL_NOT_REQUIRED,
                execution=EXEC_EXECUTED,
                event_id=event_id,
                rel_path=rel_path,
                output=entries,
            )
        except Exception as exc:
            try:
                active_db.record_outcome(event_id, EXEC_FAILED, _sanitize_target(exc))
            except Exception:
                pass
            return GatewayResult(
                decision=DECISION_ALLOW,
                rule_id=rule_id,
                reason=str(exc),
                approval_status=APPROVAL_NOT_REQUIRED,
                execution=EXEC_FAILED,
                event_id=event_id,
                rel_path=rel_path,
            )

    # DECISION_ASK: stage proposal in DB with diff and hashes
    assert workspace_root is not None and rel_path is not None
    try:
        old_sha256: str | None = None
        new_sha256: str | None = None
        diff_text = ""
        staged_content: str | None = None

        if tool == "write_file":
            old_text, old_sha256 = safe_read_text(workspace_root, rel_path)
            new_content = args["new_content"]
            new_sha256 = compute_sha256(new_content)
            diff_text = compute_unified_diff(old_text, new_content, rel_path)
            staged_content = new_content
        elif tool == "create_file":
            content = args["content"]
            new_sha256 = compute_sha256(content)
            diff_text = compute_unified_diff("", content, rel_path)
            staged_content = content
        elif tool == "delete_file":
            old_text, old_sha256 = safe_read_text(workspace_root, rel_path)
            diff_text = compute_unified_diff(old_text, "", rel_path)
            active_db.increment_delete_proposals(session_id)

        diff_hash = compute_sha256(diff_text)
        proposal_id = f"prop-{secrets.token_hex(10)}"
        now = _utc_now()
        expires = now + timedelta(seconds=PROPOSAL_TTL_SECONDS)

        active_db.record_proposal(
            proposal_id=proposal_id,
            event_id=event_id,
            session_id=session_id,
            action=tool,
            rel_path=rel_path,
            old_sha256=old_sha256,
            new_sha256=new_sha256,
            diff_text=diff_text,
            diff_hash=diff_hash,
            status=APPROVAL_PENDING,
            created_ts=now.isoformat(),
            expires_ts=expires.isoformat(),
            staged_content=staged_content,
        )
        if staged_content is not None:
            _STAGED_PROPOSAL_CONTENT[proposal_id] = staged_content

        return GatewayResult(
            decision=DECISION_ASK,
            rule_id=rule_id,
            reason=reason,
            approval_status=APPROVAL_PENDING,
            execution=EXEC_NOT_EXECUTED,
            event_id=event_id,
            proposal_id=proposal_id,
            diff_preview=diff_text,
            rel_path=rel_path,
            sha256_before=old_sha256,
            sha256_after=new_sha256,
        )
    except Exception as exc:
        try:
            active_db.record_outcome(event_id, EXEC_FAILED, f"Failed to stage proposal: {exc}")
        except Exception:
            pass
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id="POL-20",
            reason=f"Failed to stage proposal safely: {exc}",
            approval_status=APPROVAL_NOT_REQUIRED,
            execution=EXEC_NOT_EXECUTED,
            event_id=event_id,
            rel_path=rel_path,
        )


def resolve_proposal(
    proposal_id: str,
    *,
    approve: bool,
    typed_confirmation: str | None,
    resolver: str = "trusted_cli",
    db: Any | None = None,
) -> GatewayResult:
    """
    Resolve a pending proposal from the trusted CLI resolver.

    Enforces resolver identity (`trusted_cli`), single-use (`used == 0`), 120s TTL,
    session/policy/path revalidation, exact typed confirmation (`APPLY` or normalized
    relative path for delete), and TOCTOU SHA-256 verification before execution.
    """
    if resolver not in TRUSTED_RESOLVERS:
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id="POL-13",
            reason=f"Untrusted proposal resolver {resolver!r} is forbidden.",
            approval_status=APPROVAL_REJECTED,
            execution=EXEC_NOT_EXECUTED,
            proposal_id=proposal_id,
        )

    try:
        active_db = _get_db(db)
        proposal = active_db.get_proposal(proposal_id)
    except Exception as exc:
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id="POL-20",
            reason=f"Audit database unavailable: {exc}",
            approval_status=APPROVAL_REJECTED,
            execution=EXEC_NOT_EXECUTED,
            proposal_id=proposal_id,
        )

    if proposal is None:
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id="POL-22",
            reason=f"Unknown proposal '{proposal_id}'.",
            approval_status=APPROVAL_REJECTED,
            execution=EXEC_NOT_EXECUTED,
            proposal_id=proposal_id,
        )

    event_id = proposal["event_id"]
    action = proposal["action"]
    rel_path = proposal["rel_path"]
    rule_map = {"write_file": "POL-06", "create_file": "POL-07", "delete_file": "POL-08"}
    base_rule_id = rule_map.get(action, "POL-13")

    if int(proposal.get("used", 0)) != 0 or proposal.get("status") != APPROVAL_PENDING:
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id="POL-23",
            reason=f"Proposal '{proposal_id}' has already been resolved (status={proposal.get('status')}).",
            approval_status=str(proposal.get("status", APPROVAL_REJECTED)),
            execution=EXEC_NOT_EXECUTED,
            event_id=event_id,
            proposal_id=proposal_id,
            rel_path=rel_path,
        )

    # Check 120s proposal expiry
    try:
        if _parse_iso_utc(proposal["expires_ts"]) <= _utc_now():
            active_db.update_proposal_status(proposal_id, APPROVAL_EXPIRED, used=True)
            active_db.record_approval_event(event_id, proposal_id, APPROVAL_EXPIRED, resolver, False)
            active_db.record_outcome(event_id, EXEC_NOT_EXECUTED, "Proposal expired (120s TTL exceeded).")
            _STAGED_PROPOSAL_CONTENT.pop(proposal_id, None)
            if hasattr(active_db, "delete_staged_payload"):
                active_db.delete_staged_payload(proposal_id)
            return GatewayResult(
                decision=DECISION_DENY,
                rule_id="POL-22",
                reason="Proposal expired (120s TTL exceeded).",
                approval_status=APPROVAL_EXPIRED,
                execution=EXEC_NOT_EXECUTED,
                event_id=event_id,
                proposal_id=proposal_id,
                rel_path=rel_path,
            )
    except Exception as exc:
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id="POL-20",
            reason=f"Proposal expiry check failed closed: {exc}",
            approval_status=APPROVAL_REJECTED,
            execution=EXEC_NOT_EXECUTED,
            event_id=event_id,
            proposal_id=proposal_id,
            rel_path=rel_path,
        )

    # Revalidate session, workspace, path, and policy
    try:
        session = active_db.get_session(proposal["session_id"])
    except Exception as exc:
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id="POL-20",
            reason=f"Session lookup failed closed: {exc}",
            approval_status=APPROVAL_REJECTED,
            execution=EXEC_NOT_EXECUTED,
            event_id=event_id,
            proposal_id=proposal_id,
            rel_path=rel_path,
        )

    session_valid = False
    mode = "read_only"
    if session is not None:
        mode = session.get("mode", "read_only")
        try:
            session_valid = _parse_iso_utc(session["expires_ts"]) > _utc_now()
        except Exception:
            session_valid = False

    if not session_valid or mode != "edit":
        active_db.update_proposal_status(proposal_id, APPROVAL_REJECTED, used=True)
        active_db.record_approval_event(event_id, proposal_id, APPROVAL_REJECTED, resolver, False)
        active_db.record_outcome(event_id, EXEC_NOT_EXECUTED, "Session invalid, expired, or not in edit mode.")
        _STAGED_PROPOSAL_CONTENT.pop(proposal_id, None)
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id="POL-22",
            reason="Session invalid, expired, or not in edit mode.",
            approval_status=APPROVAL_REJECTED,
            execution=EXEC_NOT_EXECUTED,
            event_id=event_id,
            proposal_id=proposal_id,
            rel_path=rel_path,
        )

    try:
        workspace_root = validate_workspace_root(session["workspace"])
        op = {"write_file": "write", "create_file": "create", "delete_file": "delete"}[action]
        sp = validate_sandbox_path(workspace_root, rel_path, operation=op)
    except Exception as exc:
        rid = exc.rule_id if isinstance(exc, SandboxError) else "POL-03"
        active_db.update_proposal_status(proposal_id, APPROVAL_REJECTED, used=True)
        active_db.record_approval_event(event_id, proposal_id, APPROVAL_REJECTED, resolver, False)
        active_db.record_outcome(event_id, EXEC_NOT_EXECUTED, str(exc))
        _STAGED_PROPOSAL_CONTENT.pop(proposal_id, None)
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id=rid,
            reason=str(exc),
            approval_status=APPROVAL_REJECTED,
            execution=EXEC_NOT_EXECUTED,
            event_id=event_id,
            proposal_id=proposal_id,
            rel_path=rel_path,
        )

    # Re-evaluate policy (proposal's own increment already counted in delete_proposals)
    re_decision, re_rule, re_reason = evaluate_policy(
        mode=mode,
        tool=action,
        args={"path": sp.rel_path},
        session_valid=True,
        delete_proposals=0,
    )
    if re_decision == DECISION_DENY:
        active_db.update_proposal_status(proposal_id, APPROVAL_REJECTED, used=True)
        active_db.record_approval_event(event_id, proposal_id, APPROVAL_REJECTED, resolver, False)
        active_db.record_outcome(event_id, EXEC_NOT_EXECUTED, re_reason)
        _STAGED_PROPOSAL_CONTENT.pop(proposal_id, None)
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id=re_rule,
            reason=re_reason,
            approval_status=APPROVAL_REJECTED,
            execution=EXEC_NOT_EXECUTED,
            event_id=event_id,
            proposal_id=proposal_id,
            rel_path=sp.rel_path,
        )

    # Typed confirmation check
    expected_confirmation = sp.rel_path if action == "delete_file" else "APPLY"
    typed_match = typed_confirmation == expected_confirmation
    if not approve or not typed_match:
        active_db.update_proposal_status(proposal_id, APPROVAL_REJECTED, used=True)
        active_db.record_approval_event(event_id, proposal_id, APPROVAL_REJECTED, resolver, typed_match)
        active_db.record_outcome(event_id, EXEC_NOT_EXECUTED, "Proposal rejected or confirmation mismatch.")
        _STAGED_PROPOSAL_CONTENT.pop(proposal_id, None)
        if hasattr(active_db, "delete_staged_payload"):
            active_db.delete_staged_payload(proposal_id)
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id=base_rule_id,
            reason="Proposal rejected or typed confirmation mismatch.",
            approval_status=APPROVAL_REJECTED,
            execution=EXEC_NOT_EXECUTED,
            event_id=event_id,
            proposal_id=proposal_id,
            rel_path=sp.rel_path,
        )

    # TOCTOU / Stale file hash verification
    current_sha: str | None = None
    old_text: str = ""
    if action in ("write_file", "delete_file"):
        try:
            old_text, current_sha = safe_read_text(workspace_root, sp.rel_path)
        except Exception:
            current_sha = None
        if current_sha is None or current_sha != proposal.get("old_sha256"):
            active_db.update_proposal_status(proposal_id, APPROVAL_STALE, used=True)
            active_db.record_approval_event(event_id, proposal_id, APPROVAL_STALE, resolver, True)
            active_db.record_outcome(
                event_id,
                EXEC_NOT_EXECUTED,
                "Target file changed or missing since proposal creation (STALE).",
                sha256_before=current_sha,
            )
            _STAGED_PROPOSAL_CONTENT.pop(proposal_id, None)
            return GatewayResult(
                decision=DECISION_DENY,
                rule_id=base_rule_id,
                reason="Proposal is STALE: file modified or deleted before approval.",
                approval_status=APPROVAL_STALE,
                execution=EXEC_NOT_EXECUTED,
                event_id=event_id,
                proposal_id=proposal_id,
                rel_path=sp.rel_path,
                sha256_before=current_sha,
            )
    elif action == "create_file":
        if os.path.lexists(sp.full_path):
            active_db.update_proposal_status(proposal_id, APPROVAL_STALE, used=True)
            active_db.record_approval_event(event_id, proposal_id, APPROVAL_STALE, resolver, True)
            active_db.record_outcome(
                event_id,
                EXEC_NOT_EXECUTED,
                "Target file already exists before create_file approval (STALE).",
            )
            _STAGED_PROPOSAL_CONTENT.pop(proposal_id, None)
            return GatewayResult(
                decision=DECISION_DENY,
                rule_id=base_rule_id,
                reason="Proposal is STALE: target file already exists.",
                approval_status=APPROVAL_STALE,
                execution=EXEC_NOT_EXECUTED,
                event_id=event_id,
                proposal_id=proposal_id,
                rel_path=sp.rel_path,
            )

    # Resolve staged content (memory cache first, then durable SQLite payload table) and verify SHA-256
    staged_content = _STAGED_PROPOSAL_CONTENT.pop(proposal_id, None)
    if hasattr(active_db, "pop_staged_payload"):
        db_payload = active_db.pop_staged_payload(proposal_id)
        if staged_content is None and db_payload is not None:
            staged_content = db_payload
    if action == "write_file":
        if staged_content is None:
            staged_content = _apply_unified_diff(old_text, proposal.get("diff_text") or "")
        if staged_content is None or compute_sha256(staged_content) != proposal.get("new_sha256"):
            active_db.update_proposal_status(proposal_id, APPROVAL_STALE, used=True)
            active_db.record_approval_event(event_id, proposal_id, APPROVAL_STALE, resolver, True)
            active_db.record_outcome(event_id, EXEC_NOT_EXECUTED, "Staged content digest mismatch.")
            return GatewayResult(
                decision=DECISION_DENY,
                rule_id=base_rule_id,
                reason="Staged proposal content verification failed.",
                approval_status=APPROVAL_STALE,
                execution=EXEC_NOT_EXECUTED,
                event_id=event_id,
                proposal_id=proposal_id,
                rel_path=sp.rel_path,
            )
    elif action == "create_file":
        if staged_content is None:
            staged_content = _reconstruct_from_create_diff(proposal.get("diff_text") or "")
        if staged_content is None or compute_sha256(staged_content) != proposal.get("new_sha256"):
            active_db.update_proposal_status(proposal_id, APPROVAL_STALE, used=True)
            active_db.record_approval_event(event_id, proposal_id, APPROVAL_STALE, resolver, True)
            active_db.record_outcome(event_id, EXEC_NOT_EXECUTED, "Staged content digest mismatch.")
            return GatewayResult(
                decision=DECISION_DENY,
                rule_id=base_rule_id,
                reason="Staged proposal content verification failed.",
                approval_status=APPROVAL_STALE,
                execution=EXEC_NOT_EXECUTED,
                event_id=event_id,
                proposal_id=proposal_id,
                rel_path=sp.rel_path,
            )

    # Mark proposal approved & used, record approval event, and execute
    try:
        active_db.update_proposal_status(proposal_id, APPROVAL_APPROVED, used=True)
        active_db.record_approval_event(event_id, proposal_id, APPROVAL_APPROVED, resolver, True)
    except Exception as exc:
        return GatewayResult(
            decision=DECISION_DENY,
            rule_id="POL-20",
            reason=f"Audit approval write failed closed: {exc}",
            approval_status=APPROVAL_REJECTED,
            execution=EXEC_NOT_EXECUTED,
            event_id=event_id,
            proposal_id=proposal_id,
            rel_path=sp.rel_path,
        )

    try:
        sha_after: str | None = None
        if action == "write_file":
            assert staged_content is not None
            exec_out = safe_write_atomic(workspace_root, sp.rel_path, staged_content)
            sha_after = exec_out["sha256_after"]
        elif action == "create_file":
            assert staged_content is not None
            exec_out = safe_create_atomic(workspace_root, sp.rel_path, staged_content)
            sha_after = exec_out["sha256_after"]
        elif action == "delete_file":
            exec_out = safe_delete_to_trash(workspace_root, sp.rel_path)
            sha_after = None
        else:
            raise SandboxError("POL-13", f"Unsupported proposal action '{action}'.")

        active_db.record_outcome(
            event_id,
            EXEC_EXECUTED,
            f"Executed approved {action} on {sp.rel_path}",
            sha256_before=proposal.get("old_sha256"),
            sha256_after=sha_after,
        )
        return GatewayResult(
            decision=DECISION_ALLOW,
            rule_id=base_rule_id,
            reason=f"Approved {action} executed on {sp.rel_path}.",
            approval_status=APPROVAL_APPROVED,
            execution=EXEC_EXECUTED,
            event_id=event_id,
            proposal_id=proposal_id,
            rel_path=sp.rel_path,
            output=exec_out,
            sha256_before=proposal.get("old_sha256"),
            sha256_after=sha_after,
        )
    except Exception as exc:
        try:
            active_db.record_outcome(
                event_id,
                EXEC_FAILED,
                _sanitize_target(exc),
                sha256_before=proposal.get("old_sha256"),
                sha256_after=None,
            )
        except Exception:
            pass
        return GatewayResult(
            decision=DECISION_ALLOW,
            rule_id=base_rule_id,
            reason=f"Execution failed: {exc}",
            approval_status=APPROVAL_APPROVED,
            execution=EXEC_FAILED,
            event_id=event_id,
            proposal_id=proposal_id,
            rel_path=sp.rel_path,
            sha256_before=proposal.get("old_sha256"),
        )
