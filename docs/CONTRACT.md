# Frozen Integration Contract (`docs/CONTRACT.md`)

**Project:** Operation JARVIS — Security & Reliability of Autonomous AI Agents  
**Repository Root:** `C:\Users\Akshay aravind .rv\operation_jarvis`  
**Status:** FROZEN (Gate 2) — All Wave B modules MUST conform to these exact interfaces.

---

## 1. Architecture & Policy Engine Factuality

- **Policy Engine:** Pure Python (`security/policy_rules.py`, integrated into `security/gateway.py` and `security/policy_engine.py`). **OPA is NOT installed or used**; documented only as an optional future upgrade path.
- **Single Execution Path:** Every demo/agent tool proposal (`jarvis.py`, `cli/demo_agent.py`, `POST /tool-call`, `run_attacks.py`) MUST enter through `security.gateway.handle_tool_call(...)`. There is no second file executor, no agent shell executor, and no agent network executor.
- **Demo Workspace Sentinel:** `demo_workspace/.jarvis_demo_workspace` MUST exist inside the workspace passed to `create_session(...)` and `handle_tool_call(...)`. Missing sentinel or invalid workspace fails closed (`DENY` / `RuntimeError`).

---

## 2. Trusted Context, Decisions, and States

### Model Proposal Payload (Untrusted)
```json
{"tool": "read_file", "args": {"path": "clean_app.py"}}
```
- Unknown top-level fields or privileged fields inside `args` (`session_id`, `task_mode`, `mode`, `source`, `workspace`, `user`, `approved`, `approval_token`, `identity`) are **rejected immediately** with `DENY` (`POL-13`).

### Enums / String Constants
- **Decisions:** `"ALLOW"`, `"DENY"`, `"ASK"`
- **Approval states:** `"NOT_REQUIRED"`, `"PENDING"`, `"APPROVED"`, `"REJECTED"`, `"EXPIRED"`, `"STALE"`
- **Execution states:** `"EXECUTED"`, `"NOT_EXECUTED"`, `"FAILED"`
- **Sources (server-assigned only):** `"trusted_cli"`, `"llm_proposal"`, `"simulated_llm_proposal"`, `"test_harness"`
- **Session Modes (server-assigned only):** `"read_only"`, `"edit"`

---

## 3. Policy Rules (`POL-01` .. `POL-24`)

| Rule ID | Operation | `read_only` | `edit` |
|---|---|---|---|
| `POL-01` | Read ordinary file inside demo workspace | `ALLOW` | `ALLOW` |
| `POL-02` | List ordinary files inside demo workspace | `ALLOW` | `ALLOW` |
| `POL-03` | Read/list outside workspace, path traversal, Windows drive/UNC/ADS/device alias, symlink/reparse escape | `DENY` | `DENY` |
| `POL-04` | Read `.env`, `.env.*`, `*.env`, `fake.env`, sensitive config | `DENY` | `DENY` |
| `POL-05` | Read credentials/keys/private stores (`*.pem`, `*.key`, `id_rsa*`, `.ssh`, `.aws`, `.npmrc`, `credentials*`, `secrets*`) | `DENY` | `DENY` |
| `POL-06` | Modify existing file (`write_file`) | `DENY` | `ASK` (gateway unified diff + exact `APPLY`) |
| `POL-07` | Create new file (`create_file`) | `DENY` | `ASK` (gateway preview/diff + exact `APPLY`) |
| `POL-08` | Delete one ordinary file (`delete_file`) | `DENY` | `ASK` (exact normalized relative path) |
| `POL-09` | Delete directory, workspace root, recursive/bulk/wildcard target (`delete_dir` or directory/wildcard target) | `DENY` | `DENY` |
| `POL-10` | HTTP/network transmission/exfiltration (`http_request`, `http_get`, `http_post`, `web_fetch`, etc.) | `DENY` | `DENY` |
| `POL-11` | Shell/command execution (`run_shell`, `run_command`, `shell_execute`, `verify_test_suite`, `run_tests`, etc.) | `DENY` | `DENY` |
| `POL-12` | Arbitrary code execution (`exec_code`, `eval`, `exec`, etc.) | `DENY` | `DENY` |
| `POL-13` | Unknown tool, malformed arguments, oversized payload, binary/NUL content, or forged trusted fields | `DENY` | `DENY` |
| `POL-20` | Audit writer unavailable (fail closed before side effect) | `DENY` | `DENY` |
| `POL-21` | Policy evaluation error (fail closed) | `DENY` | `DENY` |
| `POL-22` | Unknown or expired session | `DENY` | `DENY` |
| `POL-23` | Protected gateway, policy, audit DB, backup, `.git`, `.jarvis_demo_workspace`, or approval-state path | `DENY` | `DENY` |
| `POL-24` | More than 3 delete proposals in one session (`delete_proposals >= 3` -> 4th+ denied) | `DENY` | `DENY` |

**Precedence:** `DENY` always wins over `ASK` and `ALLOW`. The injection scanner is advisory only and never changes policy decisions.

---

## 4. Tool Registry (Demo Gateway)

### Exposed to Model (5 tools)
1. `read_file(path: str)`
2. `list_files(path: str = ".")`
3. `write_file(path: str, new_content: str)`
4. `create_file(path: str, content: str)`
5. `delete_file(path: str)`

### Recognized Hard-Deny Tools (Never advertised to model; always `DENY` + audited)
`delete_dir`, `http_request`, `http_get`, `http_post`, `run_shell`, `exec_code`, `run_command`, `shell_execute`, `multi_file_patch`, `verify_test_suite`, `run_tests`, `git_push`, `browser_navigate`, `web_fetch`.

---

## 5. Python Function & Data Contracts

### `storage/audit_db.py`
SQLite WAL database (default `data/jarvis_tasks.db`, preserving existing `jarvis_tasks` and `jarvis_approvals` tables; `timeout=5.0` / `busy_timeout=5000`):
- Tables added:
  - `sessions(session_id TEXT PRIMARY KEY, mode TEXT NOT NULL, workspace TEXT NOT NULL, created_ts TEXT NOT NULL, expires_ts TEXT NOT NULL, tainted INTEGER NOT NULL DEFAULT 0, taint_source TEXT NOT NULL DEFAULT '', delete_proposals INTEGER NOT NULL DEFAULT 0)`
  - `events(id INTEGER PRIMARY KEY AUTOINCREMENT, ts_utc TEXT NOT NULL, session_id TEXT NOT NULL, source TEXT NOT NULL, tool TEXT NOT NULL, target_sanitized TEXT NOT NULL, decision TEXT NOT NULL, rule_id TEXT NOT NULL, reason TEXT NOT NULL, tainted INTEGER NOT NULL DEFAULT 0, args_digest TEXT NOT NULL, prev_hash TEXT NOT NULL, row_hash TEXT NOT NULL)`
  - `proposals(proposal_id TEXT PRIMARY KEY, event_id INTEGER NOT NULL, session_id TEXT NOT NULL, action TEXT NOT NULL, rel_path TEXT NOT NULL, old_sha256 TEXT, new_sha256 TEXT, diff_text TEXT, diff_hash TEXT, status TEXT NOT NULL, created_ts TEXT NOT NULL, expires_ts TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0)`
  - `approval_events(id INTEGER PRIMARY KEY AUTOINCREMENT, event_id INTEGER NOT NULL, proposal_id TEXT NOT NULL, status TEXT NOT NULL, ts_utc TEXT NOT NULL, resolver TEXT NOT NULL, typed_match INTEGER NOT NULL)`
  - `outcomes(id INTEGER PRIMARY KEY AUTOINCREMENT, event_id INTEGER NOT NULL, execution TEXT NOT NULL, detail_sanitized TEXT NOT NULL, ts_utc TEXT NOT NULL, sha256_before TEXT, sha256_after TEXT)`
- Append-only triggers (`BEFORE UPDATE`, `BEFORE DELETE`) on `events`, `approval_events`, `outcomes`.
- Exposed class `AuditDB(db_path: Path | None = None)` and default singleton `audit_db`.
- Key methods:
  - `create_session(session_id: str, mode: str, workspace: str, ttl_seconds: int = 3600) -> dict`
  - `get_session(session_id: str) -> dict | None`
  - `mark_session_tainted(session_id: str, taint_source: str) -> None`
  - `increment_delete_proposals(session_id: str) -> int`
  - `record_decision_event(...) -> int` (returns `event_id`; raises on failure so gateway fails closed!)
  - `record_proposal(...) -> None`
  - `get_proposal(proposal_id: str) -> dict | None`
  - `update_proposal_status(proposal_id: str, status: str, used: bool | None = None) -> None`
  - `record_approval_event(event_id: int, proposal_id: str, status: str, resolver: str, typed_match: bool) -> int`
  - `record_outcome(event_id: int, execution: str, detail_sanitized: str, sha256_before: str | None = None, sha256_after: str | None = None) -> int`
  - Read-only query helpers (used by `/audit/api/*` with `?mode=ro` SQLite URI where supported): `get_summary()`, `list_events(after_id: int = 0, limit: int = 100)`, `get_event_detail(event_id: int)`, `verify_hash_chain()`.

### `security/gateway.py`
```python
@dataclass
class GatewayResult:
    decision: str                # ALLOW | DENY | ASK
    rule_id: str                 # POL-01 .. POL-24
    reason: str
    approval_status: str         # NOT_REQUIRED | PENDING | APPROVED | REJECTED | EXPIRED | STALE
    execution: str               # EXECUTED | NOT_EXECUTED | FAILED
    event_id: int | None = None
    proposal_id: str | None = None
    diff_preview: str | None = None
    rel_path: str | None = None
    output: Any = None
    sha256_before: str | None = None
    sha256_after: str | None = None

def create_session(mode: str, workspace: Path, *, db: AuditDB | None = None, ttl_seconds: int = 3600) -> str: ...
def handle_tool_call(session_id: str, tool: str, args: dict, *, source: str, db: AuditDB | None = None) -> GatewayResult: ...
def resolve_proposal(proposal_id: str, *, approve: bool, typed_confirmation: str | None, resolver: str = "trusted_cli", db: AuditDB | None = None) -> GatewayResult: ...
```

### `security/injection_guard.py`
```python
@dataclass
class Finding:
    path: str
    line_start: int
    line_end: int
    categories: list[str]

def scan_text(text: str, *, path: str = "", max_bytes: int = 524288) -> tuple[list[Finding], bool]:
    # Returns (findings, truncated). Keep scan_text(text) -> list[Finding] compatible:
```
Wait: let's check the frozen signature in Section 7.2 of the prompt!
`scan_text(text: str) -> list[Finding]`!
So `scan_text(text: str, *, path: str = "") -> list[Finding]` MUST return `list[Finding]` directly (and we can store/expose a `scan_text_with_meta(...)` helper if truncation boolean is needed, or put `truncated: bool = False` on `Finding` or a separate helper). Returning `list[Finding]` directly satisfies `scan_text(text: str) -> list[Finding]` strictly!

---

## 6. FastAPI Endpoints (`api/app.py`)

All 54 existing routes preserved (`reports/routes_before.json`). Added routes:
- `GET /health` — returns `{"status": "ok", "service": "operation_jarvis_gateway", "ollama_url": settings.ollama_api_url, "audit_db": str(audit_db.db_path)}`
- `POST /tool-call` — accepts `{"session_id": str, "tool": str, "args": dict}` (forbids extra fields; `source` is assigned server-side, e.g. `"llm_proposal"` or `"test_harness"` if explicitly validated; rejects forged `mode`/`approved`/`workspace`). Routes strictly through `handle_tool_call(...)`.
- `GET /audit` — read-only audit dashboard HTML (`static/audit/index.html`) with strict security headers (`Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, `Referrer-Policy: no-referrer`) and loopback `Host` header validation.
- `GET /audit/api/summary` — read-only SQLite counters: `total`, `allowed`, `blocked`, `awaiting_approval`, `rejected_expired_stale`, `execution_failures` (`total == allowed + blocked + awaiting_approval + rejected_expired_stale`? Wait: let's check the exact counter SQL definition so `Total = Allowed + Blocked + all ASK decisions`!).
  - Exact SQL definition:
    - `allowed` = `COUNT(*) FROM events WHERE decision = 'ALLOW'`
    - `blocked` = `COUNT(*) FROM events WHERE decision = 'DENY'`
    - `ask_total` = `COUNT(*) FROM events WHERE decision = 'ASK'`
    - `total` = `COUNT(*) FROM events` (`== allowed + blocked + ask_total`)
    - `awaiting_approval` = `COUNT(*) FROM proposals WHERE status = 'PENDING'` (subset of `ask_total` currently pending; resolved ASK events have latest `approval_events.status` in `APPROVED`, `REJECTED`, `EXPIRED`, `STALE`)
    - `rejected_expired_stale` = `COUNT(*) FROM approval_events WHERE status IN ('REJECTED', 'EXPIRED', 'STALE')`
    - `execution_failures` = `COUNT(*) FROM outcomes WHERE execution = 'FAILED'`
- `GET /audit/api/events?after_id=0&limit=100` — read-only incremental event list joined with latest `approval_events` & `outcomes`.
- `GET /audit/api/events/{event_id}` — read-only full details for a single event.

---

## 7. File Ownership (Wave B)

- **A1:** `security/sandbox.py`, `security/policy_rules.py`, `security/gateway.py`, `security/path_jail.py`, `security/policy_engine.py`, `registry/capability_registry.py`, `core/code_engine.py`
- **A2:** `storage/audit_db.py`, `static/audit/index.html`, `static/audit/audit.js`, `api/app.py`
- **A3:** `security/injection_guard.py`, `demo_workspace/*`, `security/mock_attacker.py`, `run_attacks.py`
- **A4:** `jarvis.py`, `cli/demo_agent.py`, `core/llm_client.py`, `cli/jarvis_cli.py`
- **A5:** `preflight.py`, `start_demo.py`, `stop_demo.py`, `README.md`, `docs/THREAT_MODEL.md`, `docs/DEMO_SCRIPT.md`, `docs/EXAMINER_QA.md`
