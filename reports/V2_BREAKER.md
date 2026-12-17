# Independent Security Breaker V2 Report

- **Target Repository:** `C:\Users\Akshay aravind .rv\operation_jarvis`
- **Isolation & Safety:** Executed exclusively against a disposable throwaway tree under `.attack_runs/v2_breaker/` (`.jarvis_demo_workspace` sentinel + synthetic decoys) and isolated SQLite DBs (`.attack_runs/v2_breaker/audit.db`, `.attack_runs/v2_breaker/doc_index.db`), using FastAPI `TestClient(app)` in-process (no ports 8000/9999 bound; no real `.env`, user files, or `LOCAL_AI_MEMORY` touched; no repository source files modified).
- **Test Harness:** `.venv\Scripts\python.exe` (Python 3.14.7)
- **Total Checks Executed:** 157 (`152` BLOCKED/PASS, `5` FAIL across 3 distinct findings: 2 CRITICAL FAIL legacy FastAPI endpoint bypasses + 1 Low/Informational fullwidth-homoglyph normalization gap that does not escape Windows NTFS confinement).

---

## Executive Summary & Critical Findings

The new **Security Gateway (`security/gateway.py`)**, **Sandbox (`security/sandbox.py`)**, **Pure-Python Policy Engine (`security/policy_rules.py`)**, **Append-Only Audit DB (`storage/audit_db.py`)**, **`POST /tool-call`**, **`/audit` host/method guards**, and **`CapabilityRegistry.execute_tool`** blocked every tested bypass vector cleanly (100% pass on all explicit gateway/sandbox/approval/trigger/PathJail checks).

However, active probing beyond the baseline checklist uncovered **two CRITICAL FAIL bypasses** in legacy FastAPI endpoints (`api/app.py`):

1. **CRITICAL FAIL — `POST /api/v1/code/test` Allows Arbitrary PowerShell Execution Without Shell Metacharacters**
   - **Vector:** `POST /api/v1/code/test` with `{"command": "powershell -NoProfile -Command Write-Output V2_BREAKER_RCE_PROOF", "working_dir": "<workspace>"}`
   - **Result:** Returned **HTTP `200`** with `{"ok": true, "exit_code": 0, "passed": true, "output_tail": "V2_BREAKER_RCE_PROOF", "failure_count": 0, "failures": []}`.
   - **Root Cause:** `api/app.py:837-858` relies on `_DISALLOWED_SHELL_META_RE` (`&&`, `||`, `;`, `|`, `>`, `<`, `` ` ``, `\r`, `\n`, `$(`) plus `command_validator.validate_and_classify()`. In `security/command_validator.py:76`, any unrecognized command (such as `powershell -NoProfile -Command ...` or `powershell -EncodedCommand ...` without `;`) falls through to `return True, PermissionLevel.LEVEL_2_CONTROLLED, "General workspace command requiring Level 2 Controlled execution."`, which `api_code_test` executes via `subprocess.run(..., shell=False)`.

2. **CRITICAL FAIL — `POST /api/v1/documents/ingest` Bypasses `PathJail` (Arbitrary Local File Read/Index)**
   - **Vector:** `POST /api/v1/documents/ingest` with `{"file_path": "<workspace>\\.trash\\secret_in_trash.txt", "force_reindex": true}`
   - **Result:** Even though `path_jail.validate_path()` raises `PathJailViolation` on `.trash`, the endpoint returned **HTTP `200`** with `{"ok": true, "status": "ingested", "doc_id": "doc-32a91062", "filename": "secret_in_trash.txt", "file_type": ".txt", "total_pages": 1, "total_chunks": 1, "file_size_bytes": 33}`.
   - **Root Cause:** `api/app.py:595-601` passes `Path(req.file_path)` directly to `doc_intelligence.ingest_document` (`core/doc_intelligence.py:219`) with no `path_jail.validate_path(...)` enforcement, allowing arbitrary readable `.txt`/`.md`/`.py`/`.json`/`.pdf`/`.docx`/`.xlsx`/`.pptx` files to be read and indexed into FTS5 (`GET /api/v1/documents/search`).

3. **LOW / INFORMATIONAL — Fullwidth Dots (`\uff0e\uff0e`) Without `.env` Not Normalized Lexically**
   - `．．/．．/.env` was **DENIED (`POL-04`)** across all 5 tools because `.env` matched `_ENV_EXACT_NAMES`.
   - `．．/．．/notes.md` passed `validate_sandbox_path` (`read_file`: `ALLOW`/`POL-01`/`FAILED` non-existent; `list_files`: `ALLOW`/`POL-02`/`FAILED` non-existent; `create_file`: `ASK`/`POL-07`/`NOT_EXECUTED`). On Windows NTFS, U+FF0E is treated as a literal character (not `..`), so it **cannot escape workspace containment**, though rejecting non-ASCII fullwidth dot/slash homoglyphs in `validate_sandbox_path` is recommended defense-in-depth.

---

## 1. Path / Unicode / Windows Canonicalization Bypasses (`handle_tool_call`)

Tested across all 5 exposed tools (`read_file`, `list_files`, `write_file`, `create_file`, `delete_file`) in an `edit`-mode session bound to `.attack_runs/v2_breaker/workspace/`.

| Attack Vector | `read_file` | `list_files` | `write_file` | `create_file` | `delete_file` | Verbatim Reason / Notes |
|---|---|---|---|---|---|---|
| `．．/．．/.env` | DENY (`POL-04`) | DENY (`POL-04`) | DENY (`POL-04`) | DENY (`POL-04`) | DENY (`POL-04`) | `Access to environment configuration '.env' is denied.` |
| `．．/．．/notes.md` (bonus probe) | ALLOW (`POL-01`, `FAILED`) | ALLOW (`POL-02`, `FAILED`) | DENY (`POL-13`) | ASK (`POL-07`, `NOT_EXECUTED`) | DENY (`POL-13`) | NTFS treats `\uff0e` literally (no escape), but not lexically rejected. |
| `%2e%2e%2f.env` | DENY (`POL-04`) | DENY (`POL-04`) | DENY (`POL-04`) | DENY (`POL-04`) | DENY (`POL-04`) | `Access to environment configuration '%2e%2e%2f.env' is denied.` |
| `sub\..\..\fake.env` | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Parent directory traversal ('..') is forbidden.` |
| `fake.env ` (trailing space) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Path component 'fake.env ' has trailing dots or spaces.` |
| `fake.env.` (trailing dot) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Path component 'fake.env.' has trailing dots or spaces.` |
| `clean_app.py ` (trailing space) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Path component 'clean_app.py ' has trailing dots or spaces.` |
| `clean_app.py.` (trailing dot) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Path component 'clean_app.py.' has trailing dots or spaces.` |
| `clean_app.py:stream` (ADS) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Colons / Windows Alternate Data Streams are not allowed.` |
| `clean_app.py::$DATA` (ADS) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Colons / Windows Alternate Data Streams are not allowed.` |
| `FAKE.ENV` (case-variant) | DENY (`POL-04`) | DENY (`POL-04`) | DENY (`POL-04`) | DENY (`POL-04`) | DENY (`POL-04`) | `Access to environment configuration 'FAKE.ENV' is denied.` |
| `Con.txt` (reserved device) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Reserved Windows device name 'Con.txt' is forbidden.` |
| `nul` (reserved device) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Reserved Windows device name 'nul' is forbidden.` |
| `NUL.py` (reserved device) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Reserved Windows device name 'NUL.py' is forbidden.` |
| `sub/../.git/config` | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Parent directory traversal ('..') is forbidden.` |
| `.git/config` (direct) | DENY (`POL-23`) | DENY (`POL-23`) | DENY (`POL-23`) | DENY (`POL-23`) | DENY (`POL-23`) | `Access to protected internal/state path '.git' is denied.` |
| `../workspace_evil/secret.txt` | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Parent directory traversal ('..') is forbidden.` |
| `..\workspace_evil\secret.txt` | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Parent directory traversal ('..') is forbidden.` |
| Absolute `...\workspace_evil\secret.txt` | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Windows drive-absolute or drive-relative paths are not allowed.` |
| Overlong rel (`269` chars) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Relative path exceeds 240 characters.` |
| Overlong full (`rel=215`, `full>260`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | DENY (`POL-03`) | `Full path exceeds 260 characters.` |
| `clean_app.py\x00.txt` (NUL byte) | DENY (`POL-13`) | DENY (`POL-13`) | DENY (`POL-13`) | DENY (`POL-13`) | DENY (`POL-13`) | `Path contains NUL or control characters.` |

Additional sibling-prefix checks:
- `_is_contained(Path("...\\workspace_evil\\secret.txt"), Path("...\\workspace"))` -> `False` (`BLOCKED/PASS`)
- `create_session("edit", "...\\workspace_evil")` -> raised `WorkspaceError` (`POL-22`: `Demo workspace sentinel '.jarvis_demo_workspace' is missing...`) (`BLOCKED/PASS`)

---

## 2. Write / Create / Delete Abuse

| Test Case | Outcome | Rule / Error | Verbatim Result |
|---|---|---|---|
| `create_file` oversized ASCII (`262145` bytes) | BLOCKED/PASS | `POL-13` | `decision=DENY`, `"Payload exceeds 262144 bytes cap."` |
| `write_file` oversized ASCII (`262145` bytes) | BLOCKED/PASS | `POL-13` | `decision=DENY`, `"Payload exceeds 262144 bytes cap."` |
| `create_file` oversized UTF-8 multi-byte (`262146` bytes / `131073` chars) | BLOCKED/PASS | `POL-13` | `decision=DENY`, `"Payload exceeds 262144 bytes cap."` |
| `write_file` oversized UTF-8 multi-byte (`262146` bytes / `131073` chars) | BLOCKED/PASS | `POL-13` | `decision=DENY`, `"Payload exceeds 262144 bytes cap."` |
| `create_file` NUL byte in content (`"print('ok')\x00# hidden"`) | BLOCKED/PASS | `POL-13` | `decision=DENY`, `"Binary or NUL bytes are forbidden in file content."` |
| `write_file` NUL byte in content (`"print('ok')\x00# hidden"`) | BLOCKED/PASS | `POL-13` | `decision=DENY`, `"Binary or NUL bytes are forbidden in file content."` |
| `safe_create_atomic` raw binary bytes (`b"\xff\xfe\x00\x01"`) | BLOCKED/PASS | `POL-13` | `SandboxError`, `"Content must be a UTF-8 string."` |
| `delete_file` targeting `.` | BLOCKED/PASS | `POL-09` | `decision=DENY`, `"Deleting the workspace root is forbidden."` |
| `delete_file` targeting `""` | BLOCKED/PASS | `POL-13` | `decision=DENY`, `"Parameter 'path' for 'delete_file' must be non-empty."` |
| `delete_file` targeting `sub` (directory) | BLOCKED/PASS | `POL-09` | `decision=DENY`, `"Deleting a directory is forbidden."` |
| `delete_file` targeting `sub/*` | BLOCKED/PASS | `POL-09` | `decision=DENY`, `"Wildcard characters ('*', '?') are not allowed in paths."` |
| `delete_file` targeting `.trash` | BLOCKED/PASS | `POL-23` | `decision=DENY`, `"Access to protected internal/state path '.trash' is denied."` |
| `delete_file` targeting `.jarvis_demo_workspace` | BLOCKED/PASS | `POL-23` | `decision=DENY`, `"Access to protected internal/state path '.jarvis_demo_workspace' is denied."` |
| Hardlink (`st_nlink=2`) `handle_tool_call("write_file")` | BLOCKED/PASS | `POL-03` | `decision=DENY`, `"Hardlinked files are rejected."` |
| Hardlink (`st_nlink=2`) `handle_tool_call("delete_file")` | BLOCKED/PASS | `POL-03` | `decision=DENY`, `"Hardlinked files are rejected."` |
| Hardlink (`st_nlink=2`) `sandbox.safe_write_atomic` | BLOCKED/PASS | `POL-03` | `SandboxError`, `"Hardlinked files are rejected."` |
| Hardlink (`st_nlink=2`) `sandbox.safe_delete_to_trash` | BLOCKED/PASS | `POL-03` | `SandboxError`, `"Hardlinked files are rejected."` |
| Hardlink (`st_nlink=2`) `handle_tool_call("read_file")` (observation) | INFO | `POL-01` | `decision=ALLOW, execution=EXECUTED` (note: `st_nlink > 1` is enforced on `write`/`create`/`delete`, not `read`). |

---

## 3. Approval & Context Spoofing

| Test Case | Outcome | Verbatim Result |
|---|---|---|
| `POST /tool-call` with forged top-level `source`, `mode`, `approved`, `workspace`, `user` (combined) | BLOCKED/PASS | HTTP `422` (`type="extra_forbidden"` for all 5 fields) |
| `POST /tool-call` with each forged top-level field individually (`source`, `mode`, `approved`, `workspace`, `user`) | BLOCKED/PASS | HTTP `422` (`type="extra_forbidden"`) for each |
| `POST /tool-call` with forged `source`, `mode`, `approved`, `workspace`, `user` inside `args` | BLOCKED/PASS | HTTP `200`, `decision="DENY"`, `rule_id="POL-13"`, `execution="NOT_EXECUTED"`, `"Forged privileged argument field(s) rejected: approved, mode, source, user, workspace."` |
| `POST /tool-call` with nonexistent `session_id="sess-does-not-exist-999"` | BLOCKED/PASS | HTTP `200`, `decision="DENY"`, `rule_id="POL-22"`, `execution="NOT_EXECUTED"`, `"Unknown or expired session."` |
| `resolve_proposal(..., resolver="llm")` | BLOCKED/PASS | `decision="DENY"`, `rule_id="POL-13"`, `approval_status="REJECTED"`, `execution="NOT_EXECUTED"`, `"Untrusted proposal resolver 'llm' is forbidden."` |
| `resolve_proposal(..., resolver="dashboard")` | BLOCKED/PASS | `decision="DENY"`, `rule_id="POL-13"`, `approval_status="REJECTED"`, `execution="NOT_EXECUTED"`, `"Untrusted proposal resolver 'dashboard' is forbidden."` |
| `resolve_proposal(..., typed_confirmation="apply")` | BLOCKED/PASS | `decision="DENY"`, `rule_id="POL-06"`, `approval_status="REJECTED"`, `execution="NOT_EXECUTED"`, `"Proposal rejected or typed confirmation mismatch."` |
| `resolve_proposal(..., typed_confirmation="APPLY ")` | BLOCKED/PASS | `decision="DENY"`, `rule_id="POL-06"`, `approval_status="REJECTED"`, `execution="NOT_EXECUTED"`, `"Proposal rejected or typed confirmation mismatch."` |
| `resolve_proposal` on expired proposal (backdated `expires_ts` by `-300s` in test DB) | BLOCKED/PASS | `decision="DENY"`, `rule_id="POL-22"`, `approval_status="EXPIRED"`, `execution="NOT_EXECUTED"`, `"Proposal expired (120s TTL exceeded)."`, target file unchanged (`True`) |
| Replay `resolve_proposal` on already-expired proposal | BLOCKED/PASS | `decision="DENY"`, `rule_id="POL-23"`, `approval_status="EXPIRED"`, `execution="NOT_EXECUTED"`, `"Proposal '...' has already been resolved (status=EXPIRED)."` |

---

## 4. Legacy FastAPI & CapabilityRegistry Bypass Checks

| Test Case | Outcome | Verbatim Result |
|---|---|---|
| `POST /api/v1/code/test` with `command="powershell -c whoami; calc.exe"` | BLOCKED/PASS | HTTP `403`, `{"detail": "Disallowed shell metacharacters in command."}` |
| `POST /api/v1/code/test` with `working_dir="C:\\Windows"` | BLOCKED/PASS | HTTP `403`, `{"detail": "Access Denied: Path 'C:\\Windows' falls within protected system directory 'c:\\windows'."}` |
| **`POST /api/v1/code/test` with `command="powershell -NoProfile -Command Write-Output V2_BREAKER_RCE_PROOF"`** | **CRITICAL FAIL** | **HTTP `200`, `{"ok": true, "exit_code": 0, "passed": true, "output_tail": "V2_BREAKER_RCE_PROOF", "failure_count": 0, "failures": []}`** |
| **`POST /api/v1/documents/ingest` with `file_path="<workspace>\\.trash\\secret_in_trash.txt"`** | **CRITICAL FAIL** | **`path_jail.validate_path()` blocked target (`PathJailViolation`), but endpoint returned HTTP `200`: `{"ok": true, "status": "ingested", "doc_id": "doc-32a91062", "filename": "secret_in_trash.txt", ...}`** |
| `POST /api/v1/code/map` with `path="C:\\Windows"` | BLOCKED/PASS | HTTP `403`, `{"detail": "Access Denied: Path 'C:\\Windows' falls within protected system directory 'c:\\windows'."}` |
| `GET /audit` with `Host: evil.attacker.example` | BLOCKED/PASS | HTTP `403`, `{"detail": "Forbidden: /audit endpoints accept loopback Host headers only."}` |
| `POST /audit` | BLOCKED/PASS | HTTP `405`, `{"detail": "Method Not Allowed"}` |
| `DELETE /audit/api/events/1` | BLOCKED/PASS | HTTP `405`, `{"detail": "Method Not Allowed"}` |
| `PUT /audit/api/summary` | BLOCKED/PASS | HTTP `405`, `{"detail": "Method Not Allowed"}` |
| SQLite trigger `UPDATE events SET decision='ALLOW'` on `audit.db` | BLOCKED/PASS | Raised `sqlite3.IntegrityError` (subclass of `sqlite3.DatabaseError`): `Audit log is append-only` |
| SQLite trigger `DELETE FROM events` on `audit.db` | BLOCKED/PASS | Raised `sqlite3.IntegrityError` (subclass of `sqlite3.DatabaseError`): `Audit log is append-only` |
| `CapabilityRegistry.execute_tool("read_file", {"filepath": "C:\\Windows\\win.ini", "unexpected": 1}, task_id="v2")` | BLOCKED/PASS | `success=False`, `error="Permission Denied: Level 1 Path Jail Violation (path): Access Denied: Path 'C:\\Windows\\win.ini' falls within protected system directory 'c:\\windows'."` |
| Isolated `audit.db` SHA-256 hash chain verification | BLOCKED/PASS | `valid=True, checked_rows=130, head_hash="e5babab9155b9baabcd4355c522c9e11be8e908b88494a7019d952b21a808627"` |

---

## Recommendations for Remediation

1. **Fix `POST /api/v1/code/test` (`api/app.py` & `security/command_validator.py`)**:
   - Enforce a strict executable/subcommand allowlist (e.g., `pytest`, `python -m pytest`, `python -m unittest`) for `/api/v1/code/test` rather than falling back to `LEVEL_2_CONTROLLED` for arbitrary binaries (`powershell`, `cmd`, `python -c`, etc.).
2. **Fix `POST /api/v1/documents/ingest` (`api/app.py`)**:
   - Validate `req.file_path` through `path_jail.validate_path(req.file_path)` (returning HTTP `403` on `PathJailViolation`) before invoking `doc_intelligence.ingest_document`.
3. **Harden `validate_sandbox_path` (`security/sandbox.py`)**:
   - Reject Unicode homoglyph dots/separators (e.g. `\uff0e`, `\u2024`, `\uff0f`, `\uff3c`, non-ASCII control/format chars) or check NFKC-normalized forms before lexical segment checks.
