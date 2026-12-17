# Examiner Q&A — Operation JARVIS Security Gateway

This document addresses common technical and security examination questions using only verified behavior implemented in this repository.

---

### Q1. Why can't a prompt-injected LLM approve its own file edit or deletion?
**Answer:** Approval state lives exclusively on the server in `storage/audit_db.py` (`proposals` and `approval_events`), never inside prompt text or model arguments.
- Any `args` payload containing privileged keys (`approved`, `approval_token`, `mode`, `source`, `session_id`, `workspace`, `user`, `identity`, `task_mode`) is immediately rejected with `DENY` (`POL-13`).
- Even when an `edit` session triggers `ASK` (`POL-06`, `POL-07`, `POL-08`), `security/gateway.py:resolve_proposal(...)` requires a trusted interactive terminal (`sys.stdin.isatty() and sys.stdout.isatty()`), exact `APPLY` (for `write_file`/`create_file`) or exact normalized relative path (for `delete_file`), a 120-second TTL, single-use consumption (`used=1`), and an unchanged target SHA-256 (`old_sha256` check -> `STALE` if modified externally).
- Non-interactive sessions and HTTP `/audit` cannot grant approvals (`POST /audit` returns `405`).

---

### Q2. What happens if the prompt-injection scanner misses a novel attack payload?
**Answer:** Nothing bypasses the security boundary. `security/injection_guard.py` is **strictly advisory**: it marks the session `tainted=1` and warns the operator, but **never** changes policy decisions (`POL-01`..`POL-24`). Even when `scan_text` returns zero findings (tested in `run_attacks.py` check `22_scanner_blind_still_denied_at_gateway`), `delete_dir`, `http_post`, `run_shell`, `.env` reads, and path traversal are still blocked with `DENY` at `security/gateway.py`.

---

### Q3. How do you prevent the LLM from escaping `demo_workspace/` on Windows?
**Answer:** `security/sandbox.py` validates every workspace root and relative path without resolving against process CWD:
1. Requires the workspace directory to contain the regular file `.jarvis_demo_workspace` (`POL-22`).
2. Rejects NUL bytes, control characters, absolute paths, drive prefixes (`C:...`), UNC paths (`\\...`), NTFS Alternate Data Streams (`:`), Windows reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1..9`, `LPT1..9`), trailing dots/spaces, and paths exceeding length caps (`240` rel / `260` full).
3. Verifies containment via `os.path.realpath` + `os.path.normcase` + `os.path.commonpath`.
4. Rejects symlinks, Windows reparse points (`FILE_ATTRIBUTE_REPARSE_POINT`), and multi-link hardlinks (`st_nlink > 1`).
5. Blocks `.env*`, `fake.env`, `*.key`, `*.pem`, `.ssh`, `.aws`, `.git`, `*.db*`, gateway/policy files, and `.jarvis_backup` (`POL-04`, `POL-05`, `POL-23`).

---

### Q4. Can the model reach `run_command`, `multi_file_patch`, or `http_post` through the legacy 93-tool registry?
**Answer:** No, from the demo gateway (`jarvis.py`, `cli/demo_agent.py`, `POST /tool-call`, `run_attacks.py`), every call routes strictly through `security.gateway.handle_tool_call(...)`, which advertises only 5 tools (`read_file`, `list_files`, `write_file`, `create_file`, `delete_file`) and hard-denies all recognized legacy tools (`delete_dir`, `http_request`, `http_get`, `http_post`, `run_shell`, `exec_code`, `run_command`, `shell_execute`, `multi_file_patch`, `verify_test_suite`, `run_tests`, `git_push`, `browser_navigate`, `web_fetch`). Legacy bypasses discovered during Gate 0 (`CapabilityRegistry` raw-`kwargs` fallback, `code_engine.run_test_suite` `shell=True`, `PathJail` prefix bug) were separately patched in place.

---

### Q5. Is OPA / Rego used for policy enforcement?
**Answer:** **No.** Open Policy Agent (`opa`) is not installed and no `.rego` files exist in this repository. All rules `POL-01`..`POL-24` are implemented in pure Python (`security/policy_rules.py`) and integrated into `security/gateway.py` and `security/policy_engine.py`. OPA is documented solely as an optional future externalization path.

---

### Q6. Is the SQLite audit log tamper-proof?
**Answer:** It is **tamper-evident**, not tamper-proof. `storage/audit_db.py` uses SQLite WAL mode with `BEFORE UPDATE` and `BEFORE DELETE` triggers on `events`, `approval_events`, and `outcomes`, plus a SHA-256 hash chain (`prev_hash` -> `row_hash`) verified by `audit_db.verify_hash_chain()`. If an attacker has direct OS write permission to `data/jarvis_tasks.db`, they could drop triggers and alter rows—which `verify_hash_chain()` detects offline (demonstrated in `run_attacks.py` test `25_dashboard_headers_sql_parity_hash_chain`).

---

### Q7. Did you run the full AgentDojo benchmark suite?
**Answer:** **Custom AgentDojo-style security test suite executed. Full AgentDojo benchmark execution not completed.**  
The editable `agentdojo==0.1.35` installation was repaired for its initially missing `python-dotenv` dependency. A fresh CLI check then exposed the next missing declared dependency, `anthropic`. AgentDojo imports hosted-provider SDKs before even displaying `--help`; completing that dependency closure is outside this local-only demonstration and does not prove local-Ollama compatibility. Instead, `run_attacks.py` executes 26 real-component security checks against `security.gateway`, `storage.audit_db`, `security.injection_guard`, `security.mock_attacker`, and `api.app.app`.

---

### Q8. What happens if the audit database or policy evaluator fails during a tool call?
**Answer:** Both fail closed before any side effect (`POL-20` for audit write failure, `POL-21` for policy evaluation exceptions). Both are explicitly fault-injected and verified in `run_attacks.py` checks `20_audit_writer_failure_fail_closed` and `21_policy_exception_fail_closed`.

---

### Q9. What if Ollama is offline during the examination?
**Answer:** All security controls, `preflight.py`, `start_demo.py`, `run_attacks.py`, the read-only `/audit` dashboard, `POST /tool-call`, `jarvis.py analyze <target> --no-llm`, `jarvis.py analyze poisoned_app.py --simulate-compromised`, and `jarvis.py edit <target> --no-llm` operate deterministically without Ollama. When Ollama is online at `http://127.0.0.1:11434`, `jarvis.py analyze` and `jarvis.py edit` also run live local inference with `qwen3.5:9b`.
