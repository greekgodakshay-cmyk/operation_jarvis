# Operation JARVIS — Root-Cause Diagnosis

**Date:** 2026-12-19 | **Branch:** `stabilize/omega-finalization`

## Proven Root Causes

1. **PowerShell `python` resolves to Microsoft Store alias**
   - `Get-Command python` returned `AppData\Local\Microsoft\WindowsApps\python.exe` (0.0.0.0 stub).
   - Working runtime is `operation_jarvis\.venv\Scripts\python.exe` (CPython 3.14.7, uv-managed).
   - Existing launchers did not auto-resolve across fallback interpreters.

2. **Cross-process approval payload loss (`security/gateway.py` & `storage/audit_db.py`)**
   - Staged file contents lived only in process-local dict `_STAGED_PROPOSAL_CONTENT`.
   - `audit_db.record_proposal()` truncated `diff_text` to `500` chars and redacted secret-like strings.
   - Proposals created in one process (`qwen` CLI / `POST /tool-call`) and approved in another (or with diffs >500 chars) failed SHA-256 verification as `STALE`.

3. **Normal PowerShell `qwen` bypassed `security.gateway` and lacked proposal approval**
   - `LOCAL_AI_MEMORY\engine\qwen_chat.py` routed file calls through legacy `capability_registry` + `policy_engine` (in-memory tokens) and JSONL `audit_logger`, never writing to `audit_db.events`.
   - `list_ollama_tools()` omitted `write_file` from `essential_names`.
   - `/approve` only handled legacy `jarvis_tasks` IDs (and had an `IndexError` when no approval ID matched).
   - No `/proposals`, `/reject`, or `/demo` commands existed.

4. **Audit dashboard disconnected from demo execution & operator approval**
   - `run_attacks.py` writes to an isolated `.attack_runs/<run-id>/audit.db`, so events never appeared on the live `/audit` dashboard (`data/jarvis_tasks.db`).
   - `static/audit/audit.js` polled only `after_id=maxEventId`, displayed UTC only, lacked search/session/severity filters, plain-language explanations, live demo controls, approval UI, light/dark mode, and architecture view.
   - `resolve_proposal()` accepted only `resolver == "trusted_cli"`, preventing loopback dashboard approvals.

5. **Manual multi-step startup & missing unified demo entrypoints**
   - Root-level `START-DEMO.ps1`, `RUN-DEMO.ps1`, `STOP-DEMO.ps1`, and double-click `START-DEMO.cmd` did not exist.

6. **External component status verification**
   - `agentdojo` package is installed in `.venv` (with logs under `data/repo_eval/final_toolkit/agentdojo/runs`). Custom scenarios are NOT official AgentDojo benchmark scores.
   - `opa` CLI/package is **not installed or used**. Policy enforcement is pure Python (`POL-01..POL-24`).
   - Ollama daemon was offline during sandbox verification; rules-only mode works deterministically with zero LLM calls.
