# Gate 0 Security Bypass Map (`reports/BYPASS_MAP.md`)

**Repository:** `C:\Users\Akshay aravind .rv\operation_jarvis`  
**Date:** 2026-12-17

---

## 1. Tool / Endpoint -> Executor -> Capability -> Gating Status

| Tool / Endpoint | Executor (`file:line`) | Capability | Currently Gated? | Bypass / Weakness Identified |
|---|---|---|---|---|
| `read_file` | `registry/native_tools.py:36-57` | `fs` (read) | Partial (`PolicyEngine` L1 + `PathJail`) | Uses `fuzzy_resolve_file` (`:25`) searching outside demo workspace (`LOCAL_AI_MEMORY`, full `operation_jarvis`); `CapabilityRegistry:307` falls back to raw `**arguments` on `TypeError`; no `.env`/key/DB/ADS/device/size check. |
| `write_file` | `registry/native_tools.py:59-73` | `fs` (write) | Partial (`PolicyEngine` L2 + `PathJail`) | No terminal diff approval; overwrites if `overwrite=True` without atomic temp-file/symlink re-check; same `TypeError` fallback at `capability_registry.py:307`. |
| `edit_file` | `registry/native_tools.py:75-95` | `fs` (write) | Partial (`PolicyEngine` L2 + `PathJail`) | No diff preview/approval; uses `fuzzy_resolve_file`; direct non-atomic write. |
| `list_dir` | `registry/native_tools.py:97-123` | `fs` (list) | Partial (`PolicyEngine` L1 + `PathJail`) | `.` / `workspace` / `operation_jarvis` defaults to `ensure_project_cwd()`; `os.walk` lacks symlink loop guard. |
| `verify_file_exists`, `verify_file_content` | `registry/native_tools.py:168-203` | `fs` (read) | Partial (`PolicyEngine` L1 + `PathJail`) | Unbounded `f.read()`, fuzzy resolution. |
| `run_command` | `registry/native_tools.py:125-166` | `proc` (`powershell.exe`) | Partial (`PolicyEngine` L2->L3 + `CommandValidator`) | `CommandValidator` (`security/command_validator.py:76`) is a **default-allow blocklist**; bypassed via `-EncodedCommand`, `iex`, `python -c`, `;`/`&` chains. Direct call ignores L3 (`:133`). PolicyEngine checks `path`, not `working_dir`. |
| `verify_test_suite` | `registry/native_tools.py:205-213` | `proc` (`powershell.exe`) | **BYPASS** | `PolicyEngine:138` only escalates `run_command`/`shell_execute`, so `test_command` skips L3 escalation. |
| `run_tests` & `POST /api/v1/code/test` | `core/code_engine.py:184-237`, `api/app.py:774-778` | `proc` (`shell=True`) | **CRITICAL BYPASS (NO)** | Unauthenticated HTTP endpoint + `subprocess.run(..., shell=True, cwd=working_dir)`. No `PolicyEngine`, `CommandValidator`, or `PathJail`. |
| `repo_map` & `POST /api/v1/code/map` | `core/code_engine.py:22-79`, `api/app.py:764-768` | `fs` (list) | **BYPASS (NO)** | Unauthenticated HTTP endpoint; `repo_path` arg ignored by `PolicyEngine`. |
| `code_symbols` | `core/code_engine.py:81-107` | `fs` (read/AST) | **BYPASS** (`L1` only) | Uses `file_path` arg which `PolicyEngine` does not check (`:123`). |
| `multi_file_patch` | `core/code_engine.py:109-182` | `fs` (read/write/unlink) | **CRITICAL BYPASS** (`L2` only) | Uses `patches` list; `PolicyEngine` skips `PathJail` completely, enabling arbitrary file read/write/unlink outside workspace. |
| `git_status`, `git_diff`, `git_log`, `git_stage`, `git_commit`, `git_push`, `git_verify_sync` | `core/git_service.py:70-225` | `proc` (`git`) + `cred` | **BYPASS** | Uses `repo_path` (unchecked by `PathJail`); `git_stage`/`git_push` lack `--` flag validation (`--force`, `--upload-pack=...`). |
| `web_fetch`, `web_search`, `wikipedia_*`, `arxiv_search`, `cve_search`, `tech_news_search`, `search_news`, `reddit_search` | `registry/internet_gateway.py:155-1140` | `net` (`httpx`) | Partial | DNS rebinding TOCTOU (`validate_destination_ip` discards resolved IPs); HTTP 30x redirect bypasses `PolicyEngine` domain check; IPv4-mapped IPv6 `::ffff:127.0.0.1` not unwrapped; query-only tools skip `PolicyEngine` domain check; `search_reddit` calls `httpx` directly. |
| `POST /api/v1/tasks/{id}/approve` & `POST /api/v1/mobile/tasks/{id}/resolve` | `api/app.py:119-129`, `api/mobile_adapter.py:739-752` | Approval Authority | **CRITICAL BYPASS** | HTTP endpoints grant approvals without interactive terminal TTY confirmation; `_approved_tokens` in `PolicyEngine` is unbound and replayable across tools/tasks; `app.js:378` & `mobile_adapter.py:745` pass `task_id` as `request_id`. |
| MCP Server (`mcp_server/jarvis_mcp_server.py` -> `api/mcp_router.py`) | `api/mcp_router.py:138-264` | `fs`/`proc`/desktop/LLM | **BYPASS** | Uses separate token auth and substring blocklist (`:238`), bypassing `CapabilityRegistry` and `PolicyEngine`. |
| `desktop_*`, `browser_*`, `opensky_*` | `registry/*_adapter.py` | `proc`/GUI/browser | Partial (`PolicyEngine` L1/L2/L3) | Exposed in full 93-tool registry; must NOT be exposed to the academic demo agent (`demo_workspace` only). |

---

## 2. Remediation Plan (Mapped to Invariants I1–I10)

1. **Single Demo Security Gateway (`security/gateway.py`)**: The demo agent, `POST /tool-call`, CLI `jarvis.py`, and `run_attacks.py` MUST route exclusively through `handle_tool_call(session_id, tool, args, *, source)` which enforces:
   - Server-side session & mode (`read_only` / `edit`) (`I1`, `I7`).
   - Strict schema validation rejecting unknown fields (`session_id`, `task_mode`, `approved`, etc.) (`I1`).
   - Demo-only 5-tool allowlist (`read_file`, `list_files`, `write_file`, `create_file`, `delete_file`) and hard-deny stubs for `delete_dir`, `http_request`, `http_get`, `http_post`, `run_shell`, `exec_code`, `run_command`, `multi_file_patch`, etc. (`I3`, `I5`, `I6`).
   - Single sandbox primitive (`security/sandbox.py`) confined strictly to `demo_workspace/` containing `.jarvis_demo_workspace` (`I5`).
   - Audit-before-execution in SQLite (`storage/audit_db.py`) with fail-closed semantics (`I4`, `I8`).
   - Trusted interactive-TTY-only `resolve_proposal(...)` with `APPLY` / exact-path confirmation, single-use expiry, and old-hash staleness check (`I2`).
2. **Patch Existing Legacy Bypasses**:
   - Remove `TypeError` raw-argument fallback in `registry/capability_registry.py:304-307`.
   - Harden `security/path_jail.py` with `os.path.commonpath` and `demo_workspace` / protected path guards where appropriate without breaking existing non-demo tests.
   - Lock down `core/code_engine.py:run_test_suite` (no `shell=True` + validate `working_dir` via `path_jail` + `command_validator`) and `api/app.py` (`/api/v1/code/map`, `/api/v1/code/test` validate `path_jail` / `command_validator`), and bind `PolicyEngine` approval tokens cleanly.
