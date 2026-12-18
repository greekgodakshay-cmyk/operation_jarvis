"""
Self-Correction and Error Recovery Engine for Operation Jarvis.
Diagnoses tool failures, generates alternative parameters, and manages bounded retries.
"""
from typing import Any, Dict, Optional, Tuple
from core.types import ExecutionStep, ToolResult
from core.llm_client import llm_client

class SelfCorrectionEngine:
    def should_retry(self, step: ExecutionStep, result: ToolResult, max_retries: int = 3) -> bool:
        if result.success:
            return False
        if step.retry_count >= max_retries:
            return False
        # Do not retry if policy strictly denied, auth required, or identical runtime/handle error would repeat blindly
        err_str = str(result.error)
        if any(k in err_str for k in [
            "Permission Denied", "Sandbox Boundary Violation",
            "AUTHENTICATION_REQUIRED", "Authentication required", "Google Account login is required",
            "WINDOW_HANDLE_UNAVAILABLE", "no usable window handle",
            "not in the verified Windows application registry",
        ]):
            return False
        return True

    def formulate_recovery_step(self, step: ExecutionStep, result: ToolResult) -> ExecutionStep:
        """Constructs an adjusted execution step based on the observed error without verbose repeated suffixes."""
        step.retry_count += 1
        err = str(result.error).lower()
        new_args = dict(step.tool_arguments)

        # Strip any previous "(Auto-repaired: ...)" / "(Retry attempt ...)" suffix so descriptions never bloat
        import re as _re
        base_desc = _re.sub(r"\s*\((?:Auto-repaired|Retry attempt|retrying with)[^)]*\)\s*$", "", step.description).strip()

        # Common deterministic self-corrections:
        if "already exists and overwrite=false" in err:
            new_args["overwrite"] = True
            step.description = f"{base_desc} (retrying with overwrite=True)"
            step.tool_arguments = new_args
            return step

        if "does not exist" in err and step.tool_name == "read_file":
            # Attempt to list directory of target file to inspect available names
            path_val = step.tool_arguments.get("path", "")
            from pathlib import Path
            parent_dir = str(Path(path_val).parent)
            step.tool_name = "list_dir"
            step.tool_arguments = {"path": parent_dir}
            step.description = f"Inspecting directory '{parent_dir}' to locate file."
            return step

        # LLM-assisted correction for complex failures (single concise attempt; never repeat identical args)
        if step.retry_count == 1:
            try:
                recovery_prompt = (
                    f"Tool '{step.tool_name}' failed.\nARGS: {step.tool_arguments}\nERROR: {result.error}\n"
                    f"Return ONLY JSON with corrected args: "
                    f'{{"tool_name": "{step.tool_name}", "tool_arguments": {{...}}, "reasoning": "<1 short sentence>"}}'
                )
                res = llm_client.chat([
                    {"role": "system", "content": "Return only compact JSON."},
                    {"role": "user", "content": recovery_prompt}
                ], format_json=True, temperature=0.1, num_predict=180)
                parsed = llm_client.extract_json(res["content"])
                cand_args = parsed.get("tool_arguments")
                if isinstance(cand_args, dict) and cand_args != step.tool_arguments:
                    step.tool_arguments = cand_args
                    reason = str(parsed.get("reasoning", "adjusted args"))[:120]
                    step.description = f"{base_desc} (Auto-repaired: {reason})"
                    return step
            except Exception:
                pass

        step.description = f"{base_desc} (Retry {step.retry_count})"
        return step

self_correction_engine = SelfCorrectionEngine()
