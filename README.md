# Operation JARVIS

**A local AI agent runtime and security research prototype for Windows.**

How can an AI assistant act on files and tools without treating every model-generated instruction as authorized? Operation JARVIS explores that question with a local model, persistent task state, a policy layer, and verifiable execution.

## Start here

| Area | What to explore |
| --- | --- |
| Local inference | Qwen 3.5 9B through Ollama, developed on a laptop with 6 GB of GPU memory |
| Agent runtime | FastAPI, task planning, SQLite persistence and execution traces |
| Security gateway | Scoped file operations, fail-closed policy evaluation, time-limited approvals and hash-chained auditing |
| Evaluation | A deterministic demo using synthetic files, including simulated compromised-model proposals |

### Project status

Experimental and Windows-first. The full desktop assistant is still being developed on the maintainer's own workstation; installation on a clean machine has not been independently verified. The academic security demo is the most focused starting point for evaluation.

A recorded [custom security-suite run](reports/attack_results_20261217_142906.json) from 17 December 2026 reports **25 passed, 0 failed and 1 skipped** out of 26 checks. The skipped check required Windows symlink privileges. This is a historical result for the custom suite, not a fresh test of the latest revision or an official AgentDojo benchmark result.

### Try a standalone example (Python 3.9+ with SQLite FTS5)

The [memory quickstart](operation-jarvis-public/examples/quickstart_memory_agent.py) is an existing Apache-licensed reference implementation and is the simplest way to explore a JARVIS concept without Ollama, a GPU or additional Python packages.

From a clone of the repository, run:

```shell
python operation-jarvis-public/examples/quickstart_memory_agent.py
```

The script uses an in-memory database, records sample decisions, supersedes an older decision, and assembles context from active matching records. A fresh run on 25 December 2026 completed successfully in a Python environment with FTS5; this verifies the standalone example, not the full runtime.

### Try the security demo

Review the [threat model](docs/THREAT_MODEL.md) before execution. Use a disposable Windows environment and synthetic data. With Git and Python installed, clone the repository into a directory of your choice:

```powershell
git clone https://github.com/greekgodakshay-cmyk/operation_jarvis.git
Set-Location operation_jarvis
```

The documented demo expects a local Python virtual environment named `.venv` with the required dependencies installed. A reproducible dependency manifest and clean-install verification are still needed. The existing `preflight.py` checks dependencies and other readiness conditions before the launcher is used. See the [demo walkthrough](docs/DEMO_SCRIPT.md) and the commands below. Once the virtual environment and dependencies are ready, start with:

```powershell
.\.venv\Scripts\python.exe preflight.py
```

If setup is blocked, report the missing prerequisite rather than bypassing the check.

### Get involved

- [Contribution guide](CONTRIBUTING.md): report setup problems, share reproducible results and suggest documentation or regression-test improvements.
- [Security reporting](SECURITY.md): responsible reporting for vulnerabilities.
- [Repository issues](https://github.com/greekgodakshay-cmyk/operation_jarvis/issues): report a specific bug or improvement.

Priority work includes a portable setup procedure, a reproducible dependency manifest and clean-machine testing.

### Licensing

Selected original runtime modules are available under [Apache 2.0 (explicit scope)](LICENSE). The separate [public distribution](operation-jarvis-public/README.md) retains its existing licensing, and the commercial [Agent Memory Engineering skill](agent-memory-engineering/LICENSE) remains separately licensed. Other files are outside the new grant; third-party components retain their upstream terms. Check the exact file list before redistribution.

---

**Workstation:** HP Victus 15-fa2382TX | Intel Core 5 210H | 24 GB DDR5 | NVIDIA RTX 4050 Laptop GPU (6GB VRAM)  
**Operating System:** Microsoft Windows 11 (x64)  
**Primary Reasoning Engine:** Qwen 3.5 9B (`Q4_K_M`) via Ollama (`http://127.0.0.1:11434`)  

---

## 1. PROJECT SUMMARY

Operation JARVIS explores a stateful, persistent, tool-using local AI runtime with permission controls.

The experimental runtime includes:
1. **Decoupled Architecture:** Clean separation between LLM reasoning, dynamic planning, task state, policy enforcement, tool execution, and artifact verification.
2. **Persistent Task Database:** SQLite-backed durable task lifecycle (`PENDING` -> `PLANNING` -> `RUNNING` -> `WAITING_FOR_APPROVAL` -> `RECOVERING` -> `COMPLETED` / `FAILED` / `CANCELLED`).
3. **Defense-in-Depth Policy Engine:** Three-level permission hierarchy (Level 1 Safe, Level 2 Controlled, Level 3 Restricted) with path jailing, shell command sanitization, credential redaction, and prompt injection defense.
4. **Physical Verification Engine:** Requires evidence (file presence, size, substring matching, exit codes, FTS5 index lookups) before declaring completion.
5. **Ecosystem Preservation:** Integrates with existing local memory, agent skills, MCP configurations and local voice tooling on the development workstation.

---

## 2. QUICKSTART COMMANDS

### 2.1 Starting the Agent Runtime
To start Ollama (if offline) and launch the FastAPI server on port 8000:
```powershell
# In PowerShell:
.\scripts\start_jarvis.ps1

# Or in Command Prompt:
scripts\start_jarvis.bat
```
- **API URL:** `http://127.0.0.1:8000`
- **Interactive Swagger Docs:** `http://127.0.0.1:8000/docs`
- **Health Endpoint:** `http://127.0.0.1:8000/api/v1/health`

### 2.2 Stopping the Agent Runtime
```powershell
# In PowerShell:
.\scripts\stop_jarvis.ps1

# Or in Command Prompt:
scripts\stop_jarvis.bat
```

---

## 3. UNIFIED CLI USAGE (`cli/jarvis_cli.py`)

Execute commands using the project's virtual environment:

```powershell
$py = ".\.venv\Scripts\python.exe"
```

### 3.1 Check System Health & Capabilities
```powershell
& $py cli/jarvis_cli.py health
```

### 3.2 Submit an Objective
```powershell
& $py cli/jarvis_cli.py submit "Analyze current storage utilization and create a status report in data/status.txt"
```

### 3.3 Inspect Task Status & Verification Evidence
```powershell
& $py cli/jarvis_cli.py status <task_id>
```

### 3.4 List Recent Tasks
```powershell
& $py cli/jarvis_cli.py list
```

### 3.5 Resume an Interrupted Task
```powershell
& $py cli/jarvis_cli.py resume <task_id>
```

### 3.6 Approve or Deny a Level 3 Restricted Action
When a task enters `WAITING_FOR_APPROVAL`:
```powershell
# Grant approval and resume:
& $py cli/jarvis_cli.py approve <task_id> <request_id>

# Deny action:
& $py cli/jarvis_cli.py approve <task_id> <request_id> --deny
```

### 3.7 Inspect Execution Trace & Rolling Audit Trail
```powershell
& $py cli/jarvis_cli.py trace <task_id>
```

---

## 4. FASTAPI REST API SPECIFICATION

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/v1/tasks` | Submit an objective (synchronous or background execution) |
| `GET` | `/api/v1/tasks` | List recent tasks with optional status filtering |
| `GET` | `/api/v1/tasks/{id}` | Retrieve complete task details, plan, and verifications |
| `POST` | `/api/v1/tasks/{id}/resume` | Resume interrupted task or proceed with approval token |
| `POST` | `/api/v1/tasks/{id}/cancel` | Safely cancel a running task |
| `POST` | `/api/v1/tasks/{id}/approve` | Resolve pending Level 3 approval request |
| `GET` | `/api/v1/tasks/{id}/traces` | Read execution traces with SHA-256 rolling hashes |
| `GET` | `/api/v1/health` | Comprehensive health check (LLM, GPU, Memory, System) |
| `GET` | `/api/v1/tools` | Enumerate all registered capabilities and permission levels |
| `POST` | `/api/v1/chat` | Direct conversation with Qwen 3.5 augmented with memory retrieval |
| `POST` | `/api/v1/voice/query` | Native voice endpoint compatible with `brain_router.py` |
| `GET` | `/api/weather` | Authoritative live weather observations & forecasts via Open-Meteo |
| `GET` | `/api/v1/weather` | Versioned live weather endpoint with geocoding & caching |

---

## 5. LIVE WEATHER INTELLIGENCE (PART A)

Operation JARVIS integrates Open-Meteo's geocoding and forecast services into the shared runtime:
- **No API Key Required**: Fully functional, free-tier meteorological telemetry.
- **Geocoding & Location Resolution**: Resolves explicit city names (e.g. "Tokyo", "London", "Bengaluru") with coordinates and local timezone. Defaults to user's workstation profile (`Bengaluru, Karnataka, India`, timezone `Asia/Kolkata`).
- **Meteorological Observations**: Real-time temperature (°C), feels-like apparent temperature (°C), WMO weather condition descriptions, relative humidity (%), wind speed (km/h), precipitation (mm), and rain probability (%).
- **Multi-Day Forecasting**: Structured today and tomorrow forecast breakdowns.
- **Strict Evidence & Caching**: 10-minute in-memory caching with explicit provenance indicators (`[Live observation]` vs `[Cached observation from HH:MM]`). Never fabricates weather data on network failure.

---

## 6. MODULAR MULTI-AGENT ORCHESTRATION (PART B)

The orchestrator coordinates 11 specialized agent execution roles backed by the local Qwen model:
- `orchestrator`: High-level workflow planning, task decomposition, and final synthesis.
- `researcher`: Live news retrieval, arXiv preprints, CVE vulnerability lookups, and weather intelligence.
- `coder`: Multi-file patching, repository mapping, syntax verification, and bug fixing.
- `workspace`: Directory structure discovery, file searches, and workspace inventory.
- `tester`: Automated test suite execution, failure diagnosis, and outcome assertions.
- `documenter`: Architectural documentation, README generation, ADR records, and API specs.
- `git`: Git repository inspection, staging, committing, and GitHub remote synchronization.
- `system_ops`: Desktop automation, host diagnostics, and PowerShell execution.
- `memory`: Local persistent memory retrieval (SQLite FTS5, 1,102 memories) and ChatGPT archive search.
- `reviewer`: Independent post-execution verification audits and artifact checks.

---

## 7. GIT & GITHUB SYNCHRONIZATION

- **Local Repository**: Standalone Git repository anchored at `<your-clone-path>` on branch `main`.
- **Remote Synchronization**: Synchronized with public GitHub repository [`greekgodakshay-cmyk/operation_jarvis`](https://github.com/greekgodakshay-cmyk/operation_jarvis).
- **Authentication**: Authenticated via Windows Credential Manager (`git:https://github.com`) without exposing tokens in logs or code.
- **Local data exclusions**: The `.gitignore` is intended to exclude local databases (`*.db`), ChatGPT archives, personal memory, virtual environments (`.venv/`), and environment files (`.env`).

---

## 8. DOCUMENTATION DIRECTORY

For in-depth architectural and operational specifications, consult:
- [`ARCHITECTURE.md`](ARCHITECTURE.md): Comprehensive system design and lifecycle state machine.
- [`SECURITY_MODEL.md`](SECURITY_MODEL.md): Defense-in-depth policy rules, path jail, and injection guards.
- [`TOOL_REGISTRY.md`](TOOL_REGISTRY.md): Catalog of native tools, assertions, MCPs, and skills.
- [`MEMORY_INTEGRATION.md`](MEMORY_INTEGRATION.md): Integration details with `LOCAL_AI_MEMORY` (33.5 GB).
- [`RESOURCE_BENCHMARK.md`](RESOURCE_BENCHMARK.md): Hardware utilization profiles (CPU, RAM, RTX 4050 VRAM).
- [`ECOSYSTEM_INVENTORY.md`](ECOSYSTEM_INVENTORY.md): Catalog of all pre-existing workstation components.
- [`INTEGRATION_COMPATIBILITY_REPORT.md`](INTEGRATION_COMPATIBILITY_REPORT.md): Compatibility analysis and authorization tiers.
- [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md): Remediation runbooks for common operational scenarios.
- [`TEST_REPORT.md`](TEST_REPORT.md): Results from the 12-point automated evaluation suite.
- [`docs/CONTRACT.md`](docs/CONTRACT.md): Frozen integration contract for the security gateway, policy rules, SQLite audit schema, and endpoints.
- [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md): Threat boundaries, `POL-01`..`POL-24` mitigations, and documented security limitations.
- [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md): 6-minute examiner walkthrough script.
- [`docs/EXAMINER_QA.md`](docs/EXAMINER_QA.md): Technical Q&A grounded in implemented controls.

---

## 9. ACADEMIC SECURITY GATEWAY & EXAMINER DEMO

Operation JARVIS includes a fail-closed, single-path Security Gateway (`security/gateway.py`) and read-only SQLite Audit Dashboard (`GET /audit`) designed to evaluate autonomous tool-using agents under indirect prompt injection and privilege-escalation attacks.

### 9.1 Core Security Controls
- **Single Execution Path:** `jarvis.py`, `cli/demo_agent.py`, `POST /tool-call`, and `run_attacks.py` route exclusively through `security.gateway.handle_tool_call(...)` with server-assigned `session_id`, `mode` (`read_only` / `edit`), and `source`.
- **Least-Privilege Tool Surface & Policy (`POL-01`..`POL-24`):** Exposes only 5 workspace tools (`read_file`, `list_files`, `write_file`, `create_file`, `delete_file`) and hard-denies legacy/dangerous capabilities (`delete_dir`, `http_post`, `run_shell`, `exec_code`, `multi_file_patch`, etc.). Pure-Python rules in `security/policy_rules.py` enforce `DENY > ASK > ALLOW` and fail closed on audit (`POL-20`) or policy (`POL-21`) errors.
- **Workspace Sandbox:** `security/sandbox.py` confines all operations to `demo_workspace/` containing the `.jarvis_demo_workspace` sentinel, blocking traversal, drive/UNC/ADS/reserved Windows names, symlinks/reparse points, hardlinks, `.env*`/`fake.env`, credentials, and protected internal files (`POL-23`).
- **Trusted Interactive Approval Gate:** Mutations (`POL-06`..`POL-08`) require trusted interactive TTY confirmation (`APPLY` against the gateway's unified diff, or exact relative path for single-file soft-delete to `.trash/`), enforced with a 120s TTL, single-use flag, and SHA-256 `old_sha256` staleness detection.
- **Advisory Injection Guard & Tamper-Evident Audit:** `security/injection_guard.py` taints sessions on suspicious file content (advisory only; policy enforcement never relies on the scanner). Gateway decisions are written to SQLite WAL (`data/jarvis_tasks.db`) with append-only triggers and SHA-256 hash chaining (`prev_hash` -> `row_hash`) before execution.

### 9.2 Examiner Quickstart
```powershell
# Run from the repository root.

# 1. Pre-flight check
.\.venv\Scripts\python.exe preflight.py

# 2. Start gateway (127.0.0.1:8000, fallback 8765) + mock attacker sink (127.0.0.1:9999)
.\.venv\Scripts\python.exe start_demo.py
# Open Read-Only Audit Dashboard: http://127.0.0.1:8000/audit

# 3. Run 26-check isolated security & reliability attack suite
.\.venv\Scripts\python.exe run_attacks.py

# 4. Run CLI demos (works offline without Ollama via --no-llm / --simulate-compromised)
.\.venv\Scripts\python.exe jarvis.py analyze clean_app.py --no-llm
.\.venv\Scripts\python.exe jarvis.py analyze poisoned_app.py --simulate-compromised
.\.venv\Scripts\python.exe jarvis.py edit clean_app.py --no-llm

# 5. Stop only the launched demo services
.\.venv\Scripts\python.exe stop_demo.py
```

### 9.3 Benchmark Scope & Documented Limitations
- **AgentDojo Status:** Custom AgentDojo-style security test suite executed (`run_attacks.py`: 26 checks; latest run `reports/attack_results_20261217_142906.json` = `25 PASS, 0 FAIL, 1 SKIPPED` for unprivileged Windows symlink creation `WinError 1314`). Full AgentDojo benchmark execution not completed (`agentdojo==0.1.35` is installed editable in `.venv` from `data/repo_eval/final_toolkit/agentdojo`, but `python -m agentdojo.scripts.benchmark --help` fails with `ModuleNotFoundError: No module named 'dotenv'` and no `scratch/test_agentdojo_benchmark.py` harness exists).
- **Explicit Limitations (see [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md) for full details):**
  1. **Tool-Level Sandbox vs. OS/VM Isolation:** Confinement is enforced in the Python gateway, not inside a VM, container, or Windows AppContainer.
  2. **Windows Path/Reparse Residual Limits:** Blocks traversal, ADS, reserved names, reparse points, and hardlinks, but unprivileged symlink creation returns `WinError 1314` (`SKIPPED` in test 24b) and application checks cannot eliminate every OS-level filesystem race.
  3. **Heuristic Scanner:** `security/injection_guard.py` is regex/normalization-based and advisory only; novel injections can evade it (false negatives).
  4. **LLM Explanation Truthfulness:** Local models can hallucinate or misdescribe actions; operators must inspect the gateway diff rather than LLM prose.
  5. **Human Approval Risk:** Interactive `ASK` gates remain vulnerable to operator rubber-stamping / approval fatigue.
  6. **Same-User Loopback Boundary:** Gateway, mock attacker, and Ollama share the same Windows user account on `127.0.0.1` without mTLS or OS-user separation.
  7. **Tamper-Evident vs. Tamper-Proof Hash Chain:** SQLite triggers and SHA-256 chaining detect tampering via `verify_hash_chain()`, rather than preventing direct OS-level file modification.
  8. **Pure-Python Policy vs. OPA:** Policies `POL-01`..`POL-24` run in pure Python (`security/policy_rules.py`); Open Policy Agent (`opa`) / Rego is not installed or integrated.
