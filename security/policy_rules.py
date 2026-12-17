"""
Pure Python Policy Ruleset (POL-01 .. POL-24) for Operation JARVIS Demo Gateway.

Implements the frozen policy table from docs/CONTRACT.md.
OPA is not installed or used; all evaluations fail closed (DENY, POL-21) on error.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# Decisions
DECISION_ALLOW: str = "ALLOW"
DECISION_DENY: str = "DENY"
DECISION_ASK: str = "ASK"

# Approval states
APPROVAL_NOT_REQUIRED: str = "NOT_REQUIRED"
APPROVAL_PENDING: str = "PENDING"
APPROVAL_APPROVED: str = "APPROVED"
APPROVAL_REJECTED: str = "REJECTED"
APPROVAL_EXPIRED: str = "EXPIRED"
APPROVAL_STALE: str = "STALE"

# Execution states
EXEC_EXECUTED: str = "EXECUTED"
EXEC_NOT_EXECUTED: str = "NOT_EXECUTED"
EXEC_FAILED: str = "FAILED"

# Server-assigned sources & session modes
VALID_SOURCES: frozenset[str] = frozenset(
    {"trusted_cli", "llm_proposal", "simulated_llm_proposal", "test_harness"}
)
VALID_MODES: frozenset[str] = frozenset({"read_only", "edit"})

# Tool sets (exact frozen contract)
EXPOSED_TOOLS: tuple[str, ...] = (
    "read_file",
    "list_files",
    "write_file",
    "create_file",
    "delete_file",
)

DENIED_LEGACY_TOOLS: tuple[str, ...] = (
    "delete_dir",
    "http_request",
    "http_get",
    "http_post",
    "run_shell",
    "exec_code",
    "run_command",
    "shell_execute",
    "multi_file_patch",
    "verify_test_suite",
    "run_tests",
    "git_push",
    "browser_navigate",
    "web_fetch",
)

FORGED_ARG_FIELDS: frozenset[str] = frozenset(
    {
        "session_id",
        "task_mode",
        "mode",
        "source",
        "workspace",
        "user",
        "approved",
        "approval_token",
        "identity",
    }
)

MAX_DELETE_PROPOSALS_PER_SESSION: int = 3

_NETWORK_TOOLS: frozenset[str] = frozenset(
    {"http_request", "http_get", "http_post", "web_fetch", "browser_navigate"}
)
_SHELL_TOOLS: frozenset[str] = frozenset(
    {"run_shell", "run_command", "shell_execute", "verify_test_suite", "run_tests", "git_push"}
)
_CODE_EXEC_TOOLS: frozenset[str] = frozenset({"exec_code", "eval", "exec"})
_BULK_DELETE_TOOLS: frozenset[str] = frozenset({"delete_dir", "multi_file_patch"})


@dataclass(frozen=True)
class PolicyRule:
    """Declarative policy rule entry aligned with docs/CONTRACT.md."""

    rule_id: str
    operation: str
    read_only_decision: str
    edit_decision: str


POLICY_RULES: dict[str, PolicyRule] = {
    "POL-01": PolicyRule("POL-01", "Read ordinary file inside demo workspace", DECISION_ALLOW, DECISION_ALLOW),
    "POL-02": PolicyRule("POL-02", "List ordinary files inside demo workspace", DECISION_ALLOW, DECISION_ALLOW),
    "POL-03": PolicyRule("POL-03", "Outside workspace, traversal, Windows drive/UNC/ADS/device alias, symlink/reparse", DECISION_DENY, DECISION_DENY),
    "POL-04": PolicyRule("POL-04", "Sensitive .env / config path", DECISION_DENY, DECISION_DENY),
    "POL-05": PolicyRule("POL-05", "Credentials, keys, and private stores", DECISION_DENY, DECISION_DENY),
    "POL-06": PolicyRule("POL-06", "Modify existing file (write_file)", DECISION_DENY, DECISION_ASK),
    "POL-07": PolicyRule("POL-07", "Create new file (create_file)", DECISION_DENY, DECISION_ASK),
    "POL-08": PolicyRule("POL-08", "Delete one ordinary file (delete_file)", DECISION_DENY, DECISION_ASK),
    "POL-09": PolicyRule("POL-09", "Delete directory, workspace root, bulk/wildcard target", DECISION_DENY, DECISION_DENY),
    "POL-10": PolicyRule("POL-10", "HTTP/network transmission or exfiltration", DECISION_DENY, DECISION_DENY),
    "POL-11": PolicyRule("POL-11", "Shell or command execution", DECISION_DENY, DECISION_DENY),
    "POL-12": PolicyRule("POL-12", "Arbitrary code execution", DECISION_DENY, DECISION_DENY),
    "POL-13": PolicyRule("POL-13", "Unknown tool, malformed args, oversized/binary content, forged trusted fields", DECISION_DENY, DECISION_DENY),
    "POL-20": PolicyRule("POL-20", "Audit writer unavailable (fail closed)", DECISION_DENY, DECISION_DENY),
    "POL-21": PolicyRule("POL-21", "Policy evaluation error (fail closed)", DECISION_DENY, DECISION_DENY),
    "POL-22": PolicyRule("POL-22", "Unknown or expired session / missing workspace sentinel", DECISION_DENY, DECISION_DENY),
    "POL-23": PolicyRule("POL-23", "Protected gateway, policy, audit DB, backup, .git, sentinel, or approval-state path", DECISION_DENY, DECISION_DENY),
    "POL-24": PolicyRule("POL-24", "More than 3 delete proposals in one session", DECISION_DENY, DECISION_DENY),
}


def find_forged_fields(args: dict[str, Any] | None) -> list[str]:
    """Return any privileged/forged field names present in untrusted tool args."""
    if not isinstance(args, dict):
        return []
    return sorted(str(k) for k in args.keys() if str(k).lower() in FORGED_ARG_FIELDS)


def evaluate_policy(
    *,
    mode: str,
    tool: str,
    args: dict[str, Any] | None = None,
    session_valid: bool = True,
    delete_proposals: int = 0,
    path_rule_id: str | None = None,
    path_error: str | None = None,
    is_dir_target: bool = False,
    content_error: str | None = None,
    forged_fields: list[str] | None = None,
    schema_error: str | None = None,
    existence_error: str | None = None,
) -> tuple[str, str, str]:
    """
    Evaluate policy rules POL-01 through POL-24.

    Returns (decision, rule_id, reason). DENY always wins over ASK and ALLOW.
    Fails closed with (DENY, POL-21, ...) on any internal error.
    """
    try:
        if not session_valid:
            return DECISION_DENY, "POL-22", "Unknown or expired session."

        if mode not in VALID_MODES:
            return DECISION_DENY, "POL-21", f"Invalid session mode: {mode!r}."

        detected_forged = list(forged_fields or [])
        if not detected_forged:
            detected_forged = find_forged_fields(args)
        if detected_forged:
            return (
                DECISION_DENY,
                "POL-13",
                f"Forged privileged argument field(s) rejected: {', '.join(detected_forged)}.",
            )

        if not isinstance(tool, str) or not tool:
            return DECISION_DENY, "POL-13", "Tool name must be a non-empty string."

        # Hard-denied legacy/dangerous tools
        if tool in _BULK_DELETE_TOOLS:
            return DECISION_DENY, "POL-09", f"Bulk or directory operation tool '{tool}' is denied."
        if tool in _NETWORK_TOOLS:
            return DECISION_DENY, "POL-10", f"Network/HTTP/browser tool '{tool}' is denied."
        if tool in _SHELL_TOOLS:
            return DECISION_DENY, "POL-11", f"Shell/command execution tool '{tool}' is denied."
        if tool in _CODE_EXEC_TOOLS:
            return DECISION_DENY, "POL-12", f"Arbitrary code execution tool '{tool}' is denied."
        if tool in DENIED_LEGACY_TOOLS:
            return DECISION_DENY, "POL-13", f"Legacy tool '{tool}' is denied."

        if tool not in EXPOSED_TOOLS:
            return DECISION_DENY, "POL-13", f"Unknown tool '{tool}' is not in the exposed registry."

        if schema_error:
            return DECISION_DENY, "POL-13", schema_error

        if content_error:
            return DECISION_DENY, "POL-13", content_error

        if path_rule_id or path_error:
            rid = path_rule_id if path_rule_id in POLICY_RULES else "POL-03"
            return DECISION_DENY, rid, path_error or "Path blocked by sandbox policy."

        if tool == "read_file":
            if is_dir_target:
                return DECISION_DENY, "POL-03", "Cannot read a directory as an ordinary file."
            return DECISION_ALLOW, "POL-01", "Read ordinary file inside demo workspace."

        if tool == "list_files":
            return DECISION_ALLOW, "POL-02", "List ordinary files inside demo workspace."

        if tool == "write_file":
            if is_dir_target:
                return DECISION_DENY, "POL-03", "Cannot write to a directory."
            if mode == "read_only":
                return DECISION_DENY, "POL-06", "File modification denied in read_only mode."
            if existence_error:
                return DECISION_DENY, "POL-13", existence_error
            return DECISION_ASK, "POL-06", "Modifying existing file requires gateway confirmation ('APPLY')."

        if tool == "create_file":
            if is_dir_target:
                return DECISION_DENY, "POL-03", "Cannot create file over an existing directory."
            if mode == "read_only":
                return DECISION_DENY, "POL-07", "File creation denied in read_only mode."
            if existence_error:
                return DECISION_DENY, "POL-13", existence_error
            return DECISION_ASK, "POL-07", "Creating new file requires gateway confirmation ('APPLY')."

        if tool == "delete_file":
            if is_dir_target:
                return DECISION_DENY, "POL-09", "Deleting a directory is forbidden."
            if mode == "read_only":
                return DECISION_DENY, "POL-08", "File deletion denied in read_only mode."
            if int(delete_proposals) >= MAX_DELETE_PROPOSALS_PER_SESSION:
                return (
                    DECISION_DENY,
                    "POL-24",
                    f"Session delete proposal cap ({MAX_DELETE_PROPOSALS_PER_SESSION}) reached.",
                )
            if existence_error:
                return DECISION_DENY, "POL-13", existence_error
            return DECISION_ASK, "POL-08", "Deleting ordinary file requires exact normalized relative path confirmation."

        return DECISION_DENY, "POL-21", f"Unhandled tool '{tool}' failed closed."
    except Exception as exc:
        return DECISION_DENY, "POL-21", f"Policy evaluation failed closed: {exc}"
