# Gate 0 Forensic Audit Report — Operation JARVIS Security & Reliability Mini-Project

**Audit Timestamp:** 2026-12-17T19:45+05:30  
**Lead Engineer:** Agent 0  
**Discovered Roots:**
- `MINI_PROJECT_ROOT`: `C:\Users\Akshay aravind .rv\operation_jarvis`
- `JARVIS_ROOT`: `C:\Users\Akshay aravind .rv\operation_jarvis`
- Topology: The academic security/reliability runtime and Operation JARVIS live in the same repository (`operation_jarvis`). Preserve this unified topology and repair/extend the security gateway, sandbox, SQLite audit, dashboard, attack harness, and CLI adapter in place.
- Out-of-scope / Protected: `C:\Users\Akshay aravind .rv\LOCAL_AI_MEMORY` (user's live memory store — do not modify or read memory records), `C:\Student_Assignment_Tracker` (unrelated academic project), `C:\AI\Backups\jarvis_baseline_20261216` (existing user backup).

---

## 1. Component Inventory

| Component | Status | File / Line or Command Evidence |
|---|---|---|
| Python Environment | WORKING | `C:\Users\Akshay aravind .rv\operation_jarvis\.venv\Scripts\python.exe` (Python 3.14.7; `fastapi==0.162.0`, `uvicorn==0.54.0`, `httpx==0.28.1`, `pydantic==2.14.3`, `pytest==9.2.0`; no `pip` module, no `ollama` PyPI pkg). |
| Ollama Local Inference | PARTIALLY WORKING (STOPPED) | Binary at `C:\Users\Akshay aravind .rv\AppData\Local\Programs\Ollama\ollama.exe`. Models on disk (`manifests-v2`): `qwen3.5:9b`, `qwen-batman:latest`, `qwen-text:latest`. Endpoint configured in `config/settings.py:27` as `http://127.0.0.1:11434` (loopback). Port 11434 is currently not listening. |
| LLM Client (`OllamaLLMClient`) | WORKING (NEEDS ADAPTER HARDENING) | `core/llm_client.py:30-390`: uses `httpx.Client` to `http://127.0.0.1:11434/api/chat`, supports `tools`/`tool_calls` (`:281-282, 314-333`), serializes through `inference_queue`. Missing `keep_alive` parameter and deterministic `seed`. |
| Policy Engine (`PolicyEngine`) | PARTIALLY WORKING | `security/policy_engine.py:20-186`: pure Python Level 1/2/3 engine (no OPA/Rego installed; `Get-Command opa` empty). Weaknesses: in-memory `_approved_tokens` set is unbound & replayable (`:31, 56-68`); checks only `arguments["path"]` (`:123, 132`); misses `working_dir`, `repo_path`, `file_path`, `patches`, `verify_test_suite`, `run_tests`. |
| OPA Integration | MISSING | `opa` binary not installed; no `.rego` files in `operation_jarvis`. Policy enforcement is pure Python. |
| Path Sandbox (`PathJail`) | PARTIALLY WORKING / WEAK | `security/path_jail.py:12-67`: uses `startswith` instead of `os.path.commonpath`; allows entire `operation_jarvis` and `LOCAL_AI_MEMORY` roots; does not block `.env*`, `*.key`, `*.pem`, `.git`, `.jarvis_backup`, DBs, ADS (`:`), Windows device names, trailing dots/spaces, hardlinks, or size caps. `native_tools.py:25` uses `fuzzy_resolve_file` across whole repos. |
| Tool Registry (`CapabilityRegistry`) | PARTIALLY WORKING / BYPASSABLE | `registry/capability_registry.py:58-370`: 93 tools registered. Calls `policy_engine.evaluate_tool_execution` (`:272`), but falls back to raw `**arguments` on `TypeError` (`:304-307`), exposes shell (`run_command`, `verify_test_suite`, `run_tests` with `shell=True`), network, git, and `multi_file_patch` without PathJail. |
| FastAPI App (`api/app.py`) | WORKING (HAS CRITICAL BYPASSES) | `api/app.py:25-798`: 54 routes. Unauthenticated `POST /api/v1/code/test` runs `shell=True` (`:774-778`); `POST /api/v1/code/map` scans arbitrary dirs (`:764-768`); `POST /api/v1/tasks/{id}/approve` allows HTTP approval (`:119-129`). Missing `/health`, `/tool-call`, `/audit`, `/audit/api/*`. |
| Audit Logging & SQLite DB | PARTIALLY WORKING | `storage/audit_logger.py:14-146`: JSONL rolling-hash log (`logs/audit_trail.jsonl`) only, NOT SQLite; not called on DENY/ASK in `CapabilityRegistry`, not fail-closed before side effects. `storage/task_db.py:17-52`: `data/jarvis_tasks.db` has `jarvis_tasks` (190 rows) & `jarvis_approvals` (0 rows). No `sessions`, `events`, `approval_events`, or `outcomes` tables. |
| Audit Dashboard | MISSING (LEGACY DASHBOARD HAS XSS/APPROVAL BUGS) | `static/dashboard/index.html` & `app.js`: legacy `/dashboard/` has `approveTask` bug (sends `taskId` instead of `request_id`), uses `innerHTML` with partial escaping, and has no read-only `/audit` event viewer or SQLite counters. |
| Prompt Injection Scanner | PARTIALLY WORKING | `security/injection_guard.py:8-47` & `registry/security_tools.py:308-412`: basic regex/tag wrapper; missing structured `scan_text(text) -> list[Finding]` with line ranges, NFKC/bidi normalization, bounded linear scan, and benign/malicious test benchmarks. |
| Demo Workspace & Fixtures | MISSING | `demo_workspace/`, `.jarvis_demo_workspace` sentinel, `clean_app.py`, `poisoned_app.py`, `fake.env`, `notes.md`, `sub/` do not exist yet. |
| Demo CLI (`jarvis.py`) & Launchers | MISSING | `cli/jarvis_cli.py` exists for task submission; root `jarvis.py` (`analyze`, `edit`, `--simulate-compromised`, `--no-llm`, interactive diff/path approval) and `start_demo.py`, `stop_demo.py`, `preflight.py`, `run_attacks.py` do not exist. |
| AgentDojo Benchmark | BROKEN / NOT INTEGRATED | `agentdojo==0.1.35` editable package in `.venv` (`data/repo_eval/final_toolkit/agentdojo`), but `python -m agentdojo.scripts.benchmark --help` fails with `ModuleNotFoundError: No module named 'dotenv'`. Prior `scratch/test_agentdojo_benchmark.py` cited in `TOOLKIT_SECURITY_REVIEW.md` does not exist on disk. |
| Ports & Runtime Services | FREE | Ports `8000`, `8765`, `9999`, `11434` are currently unbound (`netstat -ano` empty). Unrelated background `python.exe` processes exist and must not be touched. |

---

## 2. Architecture Summary & Required Adaptation

`operation_jarvis` already has a large existing runtime (54 FastAPI routes, 93 capabilities, `jarvis_tasks.db`, `static/dashboard/`). To preserve all existing routes and working functionality while strictly enforcing **I1–I10** for the Security & Reliability of Autonomous AI Agents demonstration:

1. **Preserve all existing `/api/v1/*`, `/dashboard/`, `/pwa/` routes** (while closing critical unauthenticated bypasses like `POST /api/v1/code/test` with `shell=True` or gating them safely without breaking existing tests unless they test unsafe behavior).
2. **Add the dedicated, non-bypassable Demo Security Gateway (`security/gateway.py` + `security/policy_rules.py` + `security/sandbox.py` + `storage/audit_db.py`)** as the **single execution path** for the demo agent, CLI (`jarvis.py` + `cli/jarvis_cli.py` subcommands), `POST /tool-call`, and `run_attacks.py`.
3. **Integrate with `api/app.py`** by adding `GET /health`, `POST /tool-call`, `GET /audit`, `GET /audit/api/summary`, `GET /audit/api/events`, and `GET /audit/api/events/{id}` onto the existing FastAPI app and using the existing `data/jarvis_tasks.db` (extending it with `sessions`, `events`, `approval_events`, `outcomes` tables via safe `CREATE TABLE IF NOT EXISTS` migrations so all 190 existing task rows remain intact).
4. **Reroute / Lock Down Existing Bypasses** identified in `reports/BYPASS_MAP.md` (`CapabilityRegistry.execute_tool` raw-args fallback, `code_engine.run_test_suite` `shell=True`, `code_engine.multi_file_patch` unjailed paths, `PathJail` traversal/prefix weaknesses).
