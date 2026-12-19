"""
Central Policy and Permission Enforcement Engine.
Enforces Level 1 (Safe), Level 2 (Controlled), and Level 3 (Restricted with Approval).
"""
import time
import uuid
from typing import Any, Dict, Optional, Tuple
from core.types import PermissionLevel, ToolCall, ApprovalRequest
from core.objective_classifier import is_protected_real_path
from security.path_jail import path_jail, PathJailViolation
from security.command_validator import command_validator, CommandValidationError
from security.secret_redactor import redact_structure

DEFAULT_APPROVAL_TTL_SECONDS = 120.0
SHELL_TOOL_NAMES = frozenset({
    "run_command", "shell_execute", "run_shell", "powershell", "bash",
    "exec_code", "verify_test_suite", "run_tests", "execute_command",
})
MUTATING_TOOL_NAMES = frozenset({
    "write_file", "edit_file", "create_file", "delete_file", "delete_dir",
    "multi_file_patch", "memory_delete", "move_file", "rename_file",
})

class PolicyViolationError(Exception):
    pass

class ApprovalRequiredError(Exception):
    def __init__(self, approval_request: ApprovalRequest):
        super().__init__(f"Action requires explicit user approval: {approval_request.reason}")
        self.approval_request = approval_request

class PolicyEngine:
    ALLOWED_WEB_DOMAINS = [
        "wikipedia.org",
        "wikimedia.org",
        "reddit.com",
        "open-meteo.com",
        "wttr.in"
    ]

    def __init__(self):
        # In-memory store for approved request IDs with optional tool/argument binding
        self._approved_tokens: Dict[str, Optional[Dict[str, Any]]] = {}
        self._emergency_stopped: bool = False

    def trigger_emergency_stop(self) -> Dict[str, Any]:
        """Instantly revokes all approvals and halts all execution gates."""
        self._emergency_stopped = True
        self._approved_tokens.clear()
        return {
            "ok": True,
            "status": "EMERGENCY_STOP_ACTIVATED",
            "message": "All execution channels locked. Approvals revoked."
        }

    def reset_emergency_stop(self) -> Dict[str, Any]:
        """Clears emergency stop and returns policy engine to standard operation."""
        self._emergency_stopped = False
        return {
            "ok": True,
            "status": "OPERATIONAL",
            "message": "Emergency stop cleared. Policy engine operational."
        }

    def is_emergency_stopped(self) -> bool:
        return self._emergency_stopped

    def grant_approval(
        self,
        request_id: str,
        tool_name: Optional[str] = None,
        arguments: Optional[Dict[str, Any]] = None,
        ttl_seconds: float = DEFAULT_APPROVAL_TTL_SECONDS,
    ) -> bool:
        if self._emergency_stopped:
            return False
        metadata = {
            "tool_name": tool_name,
            "arguments": redact_structure(arguments) if arguments is not None else None,
            "expires_at": time.monotonic() + max(1.0, float(ttl_seconds)),
            "used": False,
        }
        self._approved_tokens[request_id] = metadata
        return True

    def revoke_approval(self, request_id: str):
        self._approved_tokens.pop(request_id, None)

    def is_approved(
        self,
        request_id: str,
        tool_name: Optional[str] = None,
        arguments: Optional[Dict[str, Any]] = None,
        consume: bool = False,
    ) -> bool:
        if self._emergency_stopped:
            return False
        if request_id not in self._approved_tokens:
            return False
        meta = self._approved_tokens[request_id]
        if meta is not None:
            if meta.get("used"):
                return False
            exp = meta.get("expires_at")
            if exp is not None and time.monotonic() > float(exp):
                self._approved_tokens.pop(request_id, None)
                return False
            if tool_name is not None and meta.get("tool_name") not in (None, tool_name):
                return False
            if (
                arguments is not None
                and meta.get("arguments") is not None
                and meta.get("arguments") != redact_structure(arguments)
            ):
                return False
            if consume:
                meta["used"] = True
        elif consume:
            self._approved_tokens.pop(request_id, None)
        return True

    def _validate_argument_paths(self, arguments: Dict[str, Any]) -> Optional[str]:
        for key in ("path", "working_dir", "repo_path", "file_path"):
            val = arguments.get(key)
            if isinstance(val, str) and val.strip():
                try:
                    path_jail.validate_path(val)
                except PathJailViolation as e:
                    return f"Path Jail Violation ({key}): {e}"
        patches = arguments.get("patches")
        if isinstance(patches, list):
            for idx, item in enumerate(patches):
                if isinstance(item, dict):
                    pval = item.get("path")
                    if isinstance(pval, str) and pval.strip():
                        try:
                            path_jail.validate_path(pval)
                        except PathJailViolation as e:
                            return f"Path Jail Violation (patches[{idx}].path): {e}"
        return None

    def check_permission(
        self,
        tool_name: str,
        permission_level: PermissionLevel,
        arguments: Dict[str, Any],
        approval_token: Optional[str] = None,
        task_id: str = "check",
        step_number: int = 1
    ) -> Tuple[bool, str]:
        tool_call = ToolCall(
            call_id="check",
            tool_name=tool_name,
            arguments=arguments,
            permission_level=permission_level
        )
        can_exec, req, reason = self.evaluate_tool_execution(task_id, step_number, tool_call, approval_token)
        return can_exec, reason

    def evaluate_tool_execution(
        self,
        task_id: str,
        step_number: int,
        tool_call: ToolCall,
        approval_token: Optional[str] = None
    ) -> Tuple[bool, Optional[ApprovalRequest], str]:
        """
        Evaluates whether a tool call may proceed.
        Returns: (can_execute, optional_approval_request, reason)
        Fails closed on any policy evaluation exception.
        """
        try:
            # 0. Emergency Stop Interception
            if self._emergency_stopped:
                return False, None, "EMERGENCY STOP ACTIVE: All operations are strictly halted."

            # Redact secrets in arguments for security review
            clean_args = redact_structure(tool_call.arguments)
            level = tool_call.permission_level

            # 0b. Hard-deny mutating/deleting operations targeting protected real projects or memory.db
            if tool_call.tool_name in MUTATING_TOOL_NAMES:
                for key in ("path", "working_dir", "repo_path", "file_path", "target"):
                    val = tool_call.arguments.get(key)
                    if isinstance(val, str) and is_protected_real_path(val):
                        return False, None, f"Protected Path Denied (POL-23): '{val}' cannot be modified or deleted by autonomous tools."
                if tool_call.tool_name == "delete_dir":
                    return False, None, "POL-09: Directory or project deletion is unconditionally denied."

            # 0c. Always validate shell/command tools regardless of declared permission level
            if tool_call.tool_name in SHELL_TOOL_NAMES:
                cmd = tool_call.arguments.get("command") or tool_call.arguments.get("test_command") or tool_call.arguments.get("code") or ""
                is_allowed, cmd_level, reason = command_validator.validate_and_classify(str(cmd))
                if not is_allowed:
                    return False, None, f"Command Rejected (POL-11): {reason}"
                if cmd_level == PermissionLevel.LEVEL_3_RESTRICTED:
                    req = self._create_approval_request(task_id, step_number, tool_call, reason)
                    if approval_token and self.is_approved(approval_token, tool_call.tool_name, tool_call.arguments, consume=True):
                        return True, None, f"Level 3 Approved by single-use token '{approval_token}'."
                    return False, req, f"Escalated to Level 3 Restricted: {reason}"

            # Web & Internet Domain Allowlist Enforcement
            url_target = tool_call.arguments.get("url") or tool_call.arguments.get("domain") or tool_call.arguments.get("host")
            if url_target and isinstance(url_target, str) and ("://" in url_target or "." in url_target):
                import urllib.parse
                parsed = urllib.parse.urlparse(url_target if "://" in url_target else f"https://{url_target}")
                hostname = (parsed.hostname or url_target).lower().strip()
                if hostname:
                    is_domain_allowed = any(
                        hostname == allowed or hostname.endswith(f".{allowed}")
                        for allowed in self.ALLOWED_WEB_DOMAINS
                    )
                    if not is_domain_allowed:
                        return False, None, f"Domain Access Denied: Host '{hostname}' is not in the approved read-only web allowlist. Permitted domains: Wikipedia (*.wikipedia.org), Reddit (*.reddit.com), Open-Meteo (*.open-meteo.com), wttr.in."

            # Level 1 Safe: Always permitted after basic path bounds checking if path is present
            if level == PermissionLevel.LEVEL_1_SAFE:
                path_err = self._validate_argument_paths(tool_call.arguments)
                if path_err:
                    return False, None, f"Level 1 {path_err}"
                return True, None, "Level 1 Safe inspection action permitted."

            # Level 2 Controlled: Permitted if paths and commands pass validation
            if level == PermissionLevel.LEVEL_2_CONTROLLED:
                path_err = self._validate_argument_paths(tool_call.arguments)
                if path_err:
                    return False, None, f"Level 2 {path_err}"
                return True, None, "Level 2 Controlled operation validated and permitted."

            # Level 3 Restricted: Requires explicit human approval gate (single-use TTL token)
            if level == PermissionLevel.LEVEL_3_RESTRICTED:
                path_err = self._validate_argument_paths(tool_call.arguments)
                if path_err:
                    return False, None, f"Level 3 {path_err}"
                if approval_token and self.is_approved(approval_token, tool_call.tool_name, tool_call.arguments, consume=True):
                    return True, None, f"Level 3 Restricted operation approved with single-use token '{approval_token}'."

                reason = f"Restricted operation '{tool_call.tool_name}' requires human confirmation."
                req = self._create_approval_request(task_id, step_number, tool_call, reason)
                return False, req, reason

            return False, None, "Unknown permission level (fail closed)."
        except Exception as exc:
            return False, None, f"Policy evaluation failed closed (POL-21): {exc}"

    def _create_approval_request(
        self,
        task_id: str,
        step_number: int,
        tool_call: ToolCall,
        reason: str
    ) -> ApprovalRequest:
        from datetime import datetime
        req_id = f"appr-{uuid.uuid4().hex[:10]}"
        return ApprovalRequest(
            request_id=req_id,
            task_id=task_id,
            step_number=step_number,
            tool_name=tool_call.tool_name,
            arguments=redact_structure(tool_call.arguments),
            reason=reason,
            permission_level=PermissionLevel.LEVEL_3_RESTRICTED,
            created_at=datetime.now().isoformat(),
            is_granted=None
        )

policy_engine = PolicyEngine()
