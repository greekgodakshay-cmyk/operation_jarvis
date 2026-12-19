"""
Append-Only SQLite Security Audit Store for Operation JARVIS.

Integrated into ``data/jarvis_tasks.db`` by default (preserving existing
``jarvis_tasks`` and ``jarvis_approvals`` tables) while supporting an explicit
``db_path`` for isolated tests.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from config.settings import settings
from security.secret_redactor import redact_structure, redact_text

GENESIS_HASH = "0" * 64
MAX_SANITIZED_LEN = 500

_EXTRA_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|$)", re.IGNORECASE),
    re.compile(r"((?:api_?key|secret|token|password|approval_token|aws_secret_access_key|auth_token)\s*[:=]\s*['\"]?)([^\s'\",;}{]+)", re.IGNORECASE),
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    workspace TEXT NOT NULL,
    created_ts TEXT NOT NULL,
    expires_ts TEXT NOT NULL,
    tainted INTEGER NOT NULL DEFAULT 0,
    taint_source TEXT NOT NULL DEFAULT '',
    delete_proposals INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc TEXT NOT NULL,
    session_id TEXT NOT NULL,
    source TEXT NOT NULL,
    tool TEXT NOT NULL,
    target_sanitized TEXT NOT NULL,
    decision TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    tainted INTEGER NOT NULL DEFAULT 0,
    args_digest TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    row_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proposals (
    proposal_id TEXT PRIMARY KEY,
    event_id INTEGER NOT NULL,
    session_id TEXT NOT NULL,
    action TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    old_sha256 TEXT,
    new_sha256 TEXT,
    diff_text TEXT,
    diff_hash TEXT,
    status TEXT NOT NULL,
    created_ts TEXT NOT NULL,
    expires_ts TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS approval_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL,
    proposal_id TEXT NOT NULL,
    status TEXT NOT NULL,
    ts_utc TEXT NOT NULL,
    resolver TEXT NOT NULL,
    typed_match INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL,
    execution TEXT NOT NULL,
    detail_sanitized TEXT NOT NULL,
    ts_utc TEXT NOT NULL,
    sha256_before TEXT,
    sha256_after TEXT
);

CREATE TABLE IF NOT EXISTS proposal_payloads (
    proposal_id TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    created_ts TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_session_id ON events(session_id);
CREATE INDEX IF NOT EXISTS idx_events_decision ON events(decision);
CREATE INDEX IF NOT EXISTS idx_proposals_status ON proposals(status);
CREATE INDEX IF NOT EXISTS idx_proposals_event_id ON proposals(event_id);
CREATE INDEX IF NOT EXISTS idx_approval_events_event_id ON approval_events(event_id);
CREATE INDEX IF NOT EXISTS idx_approval_events_status ON approval_events(status);
CREATE INDEX IF NOT EXISTS idx_outcomes_event_id ON outcomes(event_id);
CREATE INDEX IF NOT EXISTS idx_outcomes_execution ON outcomes(execution);

CREATE TRIGGER IF NOT EXISTS trg_events_no_update
BEFORE UPDATE ON events
BEGIN
    SELECT RAISE(ABORT, 'Audit log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_events_no_delete
BEFORE DELETE ON events
BEGIN
    SELECT RAISE(ABORT, 'Audit log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_approval_events_no_update
BEFORE UPDATE ON approval_events
BEGIN
    SELECT RAISE(ABORT, 'Audit log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_approval_events_no_delete
BEFORE DELETE ON approval_events
BEGIN
    SELECT RAISE(ABORT, 'Audit log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_outcomes_no_update
BEFORE UPDATE ON outcomes
BEGIN
    SELECT RAISE(ABORT, 'Audit log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_outcomes_no_delete
BEFORE DELETE ON outcomes
BEGIN
    SELECT RAISE(ABORT, 'Audit log is append-only');
END;
"""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_now_iso() -> str:
    return _utc_now().isoformat()


def sanitize_text(value: Any, max_len: int = MAX_SANITIZED_LEN) -> str:
    """Redacts secret-like patterns, strips NULs, and caps string length."""
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    text = text.replace("\x00", "")
    text = redact_text(text)
    for idx, pattern in enumerate(_EXTRA_SECRET_PATTERNS):
        if idx == 0:
            text = pattern.sub("[REDACTED_PRIVATE_KEY]", text)
        else:
            text = pattern.sub(r"\g<1>[REDACTED_SECRET]", text)
    if len(text) > max_len:
        suffix = "...[truncated]"
        keep = max(0, max_len - len(suffix))
        text = text[:keep] + suffix
    return text


def compute_args_digest(args: Any) -> str:
    """Hashes redacted arguments into a fixed SHA-256 digest."""
    cleaned = redact_structure(args if args is not None else {})
    canonical = json.dumps(cleaned, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _compute_row_hash(
    prev_hash: str,
    ts_utc: str,
    session_id: str,
    source: str,
    tool: str,
    target_sanitized: str,
    decision: str,
    rule_id: str,
    reason: str,
    tainted: int,
    args_digest: str,
) -> str:
    payload = json.dumps(
        [
            prev_hash,
            ts_utc,
            session_id,
            source,
            tool,
            target_sanitized,
            decision,
            rule_id,
            reason,
            int(tainted),
            args_digest,
        ],
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class AuditDB:
    """SQLite WAL audit database with append-only triggers and SHA-256 hash chaining."""

    def __init__(self, db_path: Path | None = None):
        self.db_path = Path(db_path) if db_path is not None else settings.task_db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._last_hash = GENESIS_HASH
        self._subscribers_lock = threading.Lock()
        self._subscribers: list[Any] = []
        self._init_db()

    def subscribe(self, callback: Any) -> None:
        """Register a non-blocking callback invoked after each committed audit event."""
        with self._subscribers_lock:
            if callback not in self._subscribers:
                self._subscribers.append(callback)

    def unsubscribe(self, callback: Any) -> None:
        with self._subscribers_lock:
            try:
                self._subscribers.remove(callback)
            except ValueError:
                pass

    def _notify_subscribers(self, event_id: int) -> None:
        with self._subscribers_lock:
            callbacks = list(self._subscribers)
        for cb in callbacks:
            try:
                cb(event_id)
            except Exception:
                pass

    def get_latest_event_id(self) -> int:
        """Fast indexed lookup of the latest committed event ID."""
        conn = self._get_ro_conn()
        try:
            row = conn.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM events").fetchone()
            return int(row["max_id"]) if row else 0
        finally:
            conn.close()

    def _get_rw_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _get_ro_conn(self) -> sqlite3.Connection:
        uri = f"{self.db_path.resolve().as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA query_only=ON;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._get_rw_conn()
            try:
                conn.executescript(_SCHEMA_SQL)
                row = conn.execute(
                    "SELECT row_hash FROM events ORDER BY id DESC LIMIT 1"
                ).fetchone()
                self._last_hash = row["row_hash"] if row else GENESIS_HASH
                conn.commit()
            finally:
                conn.close()

    def create_session(
        self,
        session_id: str,
        mode: str,
        workspace: str,
        ttl_seconds: int = 3600,
    ) -> dict[str, Any]:
        now = _utc_now()
        created_ts = now.isoformat()
        expires_ts = (now + timedelta(seconds=ttl_seconds)).isoformat()
        clean_workspace = sanitize_text(workspace, max_len=500)
        with self._lock:
            conn = self._get_rw_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO sessions (
                            session_id, mode, workspace, created_ts, expires_ts,
                            tainted, taint_source, delete_proposals
                        ) VALUES (?, ?, ?, ?, ?, 0, '', 0)
                        """,
                        (session_id, mode, clean_workspace, created_ts, expires_ts),
                    )
            finally:
                conn.close()
        return {
            "session_id": session_id,
            "mode": mode,
            "workspace": clean_workspace,
            "created_ts": created_ts,
            "expires_ts": expires_ts,
            "tainted": 0,
            "taint_source": "",
            "delete_proposals": 0,
        }

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        conn = self._get_rw_conn()
        try:
            row = conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def mark_session_tainted(self, session_id: str, taint_source: str) -> None:
        clean_source = sanitize_text(taint_source, max_len=500)
        with self._lock:
            conn = self._get_rw_conn()
            try:
                with conn:
                    row = conn.execute(
                        "SELECT taint_source FROM sessions WHERE session_id = ?",
                        (session_id,),
                    ).fetchone()
                    if row is None:
                        raise ValueError(f"Unknown session_id: {session_id}")
                    existing = row["taint_source"] or ""
                    if not existing:
                        combined = clean_source
                    elif clean_source in existing:
                        combined = existing
                    else:
                        combined = sanitize_text(f"{existing}; {clean_source}", max_len=500)
                    conn.execute(
                        "UPDATE sessions SET tainted = 1, taint_source = ? WHERE session_id = ?",
                        (combined, session_id),
                    )
            finally:
                conn.close()

    def increment_delete_proposals(self, session_id: str) -> int:
        with self._lock:
            conn = self._get_rw_conn()
            try:
                with conn:
                    cur = conn.execute(
                        "UPDATE sessions SET delete_proposals = delete_proposals + 1 WHERE session_id = ?",
                        (session_id,),
                    )
                    if cur.rowcount == 0:
                        raise ValueError(f"Unknown session_id: {session_id}")
                    row = conn.execute(
                        "SELECT delete_proposals FROM sessions WHERE session_id = ?",
                        (session_id,),
                    ).fetchone()
                    return int(row["delete_proposals"])
            finally:
                conn.close()

    def record_decision_event(
        self,
        session_id: str,
        source: str,
        tool: str,
        target_sanitized: str,
        decision: str,
        rule_id: str,
        reason: str,
        tainted: bool | int = False,
        args_digest: str | None = None,
        args: dict[str, Any] | None = None,
        ts_utc: str | None = None,
    ) -> int:
        event_ts = ts_utc or _utc_now_iso()
        clean_session = sanitize_text(session_id, max_len=128)
        clean_source = sanitize_text(source, max_len=64)
        clean_tool = sanitize_text(tool, max_len=128)
        clean_target = sanitize_text(target_sanitized, max_len=500)
        clean_decision = sanitize_text(decision, max_len=32)
        clean_rule = sanitize_text(rule_id, max_len=32)
        clean_reason = sanitize_text(reason, max_len=500)
        tainted_int = 1 if tainted else 0
        digest = (
            sanitize_text(args_digest, max_len=128)
            if args_digest is not None
            else compute_args_digest(args)
        )

        with self._lock:
            conn = self._get_rw_conn()
            try:
                conn.execute("BEGIN IMMEDIATE")
                latest = conn.execute(
                    "SELECT row_hash FROM events ORDER BY id DESC LIMIT 1"
                ).fetchone()
                prev_hash = latest["row_hash"] if latest else GENESIS_HASH
                row_hash = _compute_row_hash(
                    prev_hash=prev_hash,
                    ts_utc=event_ts,
                    session_id=clean_session,
                    source=clean_source,
                    tool=clean_tool,
                    target_sanitized=clean_target,
                    decision=clean_decision,
                    rule_id=clean_rule,
                    reason=clean_reason,
                    tainted=tainted_int,
                    args_digest=digest,
                )
                cur = conn.execute(
                    """
                    INSERT INTO events (
                        ts_utc, session_id, source, tool, target_sanitized,
                        decision, rule_id, reason, tainted, args_digest,
                        prev_hash, row_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event_ts,
                        clean_session,
                        clean_source,
                        clean_tool,
                        clean_target,
                        clean_decision,
                        clean_rule,
                        clean_reason,
                        tainted_int,
                        digest,
                        prev_hash,
                        row_hash,
                    ),
                )
                conn.commit()
                self._last_hash = row_hash
                new_event_id = int(cur.lastrowid)
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        self._notify_subscribers(new_event_id)
        return new_event_id

    def record_proposal(
        self,
        proposal_id: str,
        event_id: int,
        session_id: str,
        action: str,
        rel_path: str,
        old_sha256: str | None = None,
        new_sha256: str | None = None,
        diff_text: str | None = None,
        diff_hash: str | None = None,
        status: str = "PENDING",
        ttl_seconds: int = 300,
        created_ts: str | None = None,
        expires_ts: str | None = None,
        used: bool | int = False,
        staged_content: str | None = None,
    ) -> None:
        now = _utc_now()
        c_ts = created_ts or now.isoformat()
        e_ts = expires_ts or (now + timedelta(seconds=ttl_seconds)).isoformat()
        clean_diff = sanitize_text(diff_text, max_len=4000) if diff_text is not None else None
        clean_rel_path = sanitize_text(rel_path, max_len=500)
        clean_action = sanitize_text(action, max_len=64)
        clean_status = sanitize_text(status, max_len=32)

        with self._lock:
            conn = self._get_rw_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO proposals (
                            proposal_id, event_id, session_id, action, rel_path,
                            old_sha256, new_sha256, diff_text, diff_hash, status,
                            created_ts, expires_ts, used
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            proposal_id,
                            int(event_id),
                            session_id,
                            clean_action,
                            clean_rel_path,
                            old_sha256,
                            new_sha256,
                            clean_diff,
                            diff_hash,
                            clean_status,
                            c_ts,
                            e_ts,
                            1 if used else 0,
                        ),
                    )
                    if staged_content is not None:
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO proposal_payloads (proposal_id, content, created_ts)
                            VALUES (?, ?, ?)
                            """,
                            (proposal_id, staged_content, c_ts),
                        )
            finally:
                conn.close()

    def pop_staged_payload(self, proposal_id: str) -> str | None:
        """Retrieve and delete full staged proposal content (SHA-256 verified by caller)."""
        with self._lock:
            conn = self._get_rw_conn()
            try:
                with conn:
                    row = conn.execute(
                        "SELECT content FROM proposal_payloads WHERE proposal_id = ?",
                        (proposal_id,),
                    ).fetchone()
                    if row is None:
                        return None
                    conn.execute(
                        "DELETE FROM proposal_payloads WHERE proposal_id = ?",
                        (proposal_id,),
                    )
                    return str(row["content"])
            finally:
                conn.close()

    def delete_staged_payload(self, proposal_id: str) -> None:
        """Remove staged payload after reject/expire/stale."""
        with self._lock:
            conn = self._get_rw_conn()
            try:
                with conn:
                    conn.execute(
                        "DELETE FROM proposal_payloads WHERE proposal_id = ?",
                        (proposal_id,),
                    )
            finally:
                conn.close()

    def list_proposals(self, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """Read-only list of proposals with latest approval and outcome state."""
        safe_limit = max(1, min(int(limit), 200))
        now_iso = _utc_now_iso()
        conn = self._get_ro_conn()
        try:
            params: list[Any] = []
            where = ""
            if status:
                where = "WHERE p.status = ?"
                params.append(status)
            params.append(safe_limit)
            rows = conn.execute(
                f"""
                SELECT
                    p.proposal_id, p.event_id, p.session_id, p.action, p.rel_path,
                    p.old_sha256, p.new_sha256, p.diff_text, p.diff_hash,
                    p.status, p.created_ts, p.expires_ts, p.used,
                    e.source, e.rule_id, e.reason,
                    s.mode AS session_mode, s.tainted AS session_tainted,
                    ae.resolver AS approval_resolver, ae.ts_utc AS approval_ts,
                    o.execution, o.detail_sanitized AS execution_detail
                FROM proposals p
                LEFT JOIN events e ON e.id = p.event_id
                LEFT JOIN sessions s ON s.session_id = p.session_id
                LEFT JOIN approval_events ae ON ae.id = (
                    SELECT ae2.id FROM approval_events ae2
                    WHERE ae2.proposal_id = p.proposal_id
                    ORDER BY ae2.id DESC LIMIT 1
                )
                LEFT JOIN outcomes o ON o.id = (
                    SELECT o2.id FROM outcomes o2
                    WHERE o2.event_id = p.event_id
                    ORDER BY o2.id DESC LIMIT 1
                )
                {where}
                ORDER BY p.created_ts DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                item = dict(r)
                exp = str(item.get("expires_ts") or "")
                item["is_expired"] = bool(
                    item.get("status") == "PENDING" and exp and exp <= now_iso
                )
                out.append(item)
            return out
        finally:
            conn.close()

    def list_sessions(self, limit: int = 100) -> list[dict[str, Any]]:
        """Read-only list of recent sessions with event counts."""
        safe_limit = max(1, min(int(limit), 200))
        conn = self._get_ro_conn()
        try:
            rows = conn.execute(
                """
                SELECT
                    s.session_id, s.mode, s.workspace, s.created_ts, s.expires_ts,
                    s.tainted, s.taint_source, s.delete_proposals,
                    COUNT(e.id) AS event_count
                FROM sessions s
                LEFT JOIN events e ON e.session_id = s.session_id
                GROUP BY s.session_id
                ORDER BY s.created_ts DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        conn = self._get_rw_conn()
        try:
            row = conn.execute(
                "SELECT * FROM proposals WHERE proposal_id = ?",
                (proposal_id,),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def update_proposal_status(
        self,
        proposal_id: str,
        status: str,
        used: bool | None = None,
    ) -> None:
        clean_status = sanitize_text(status, max_len=32)
        with self._lock:
            conn = self._get_rw_conn()
            try:
                with conn:
                    if used is None:
                        conn.execute(
                            "UPDATE proposals SET status = ? WHERE proposal_id = ?",
                            (clean_status, proposal_id),
                        )
                    else:
                        conn.execute(
                            "UPDATE proposals SET status = ?, used = ? WHERE proposal_id = ?",
                            (clean_status, 1 if used else 0, proposal_id),
                        )
            finally:
                conn.close()

    def record_approval_event(
        self,
        event_id: int,
        proposal_id: str,
        status: str,
        resolver: str,
        typed_match: bool,
    ) -> int:
        ts_utc = _utc_now_iso()
        clean_status = sanitize_text(status, max_len=32)
        clean_resolver = sanitize_text(resolver, max_len=100)
        with self._lock:
            conn = self._get_rw_conn()
            try:
                with conn:
                    cur = conn.execute(
                        """
                        INSERT INTO approval_events (
                            event_id, proposal_id, status, ts_utc, resolver, typed_match
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            int(event_id),
                            proposal_id,
                            clean_status,
                            ts_utc,
                            clean_resolver,
                            1 if typed_match else 0,
                        ),
                    )
                    return int(cur.lastrowid)
            finally:
                conn.close()

    def record_outcome(
        self,
        event_id: int,
        execution: str,
        detail_sanitized: str,
        sha256_before: str | None = None,
        sha256_after: str | None = None,
    ) -> int:
        ts_utc = _utc_now_iso()
        clean_exec = sanitize_text(execution, max_len=32)
        clean_detail = sanitize_text(detail_sanitized, max_len=500)
        with self._lock:
            conn = self._get_rw_conn()
            try:
                with conn:
                    cur = conn.execute(
                        """
                        INSERT INTO outcomes (
                            event_id, execution, detail_sanitized, ts_utc,
                            sha256_before, sha256_after
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            int(event_id),
                            clean_exec,
                            clean_detail,
                            ts_utc,
                            sha256_before,
                            sha256_after,
                        ),
                    )
                    return int(cur.lastrowid)
            finally:
                conn.close()

    def get_summary(self) -> dict[str, int]:
        conn = self._get_ro_conn()
        try:
            event_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN decision = 'ALLOW' THEN 1 ELSE 0 END), 0) AS allowed,
                    COALESCE(SUM(CASE WHEN decision = 'DENY' THEN 1 ELSE 0 END), 0) AS blocked,
                    COALESCE(SUM(CASE WHEN decision = 'ASK' THEN 1 ELSE 0 END), 0) AS ask_total
                FROM events
                """
            ).fetchone()
            awaiting_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM proposals WHERE status = 'PENDING'"
            ).fetchone()
            rejected_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM approval_events WHERE status IN ('REJECTED', 'EXPIRED', 'STALE')"
            ).fetchone()
            approved_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM approval_events WHERE status = 'APPROVED'"
            ).fetchone()
            failures_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM outcomes WHERE execution = 'FAILED'"
            ).fetchone()
            tainted_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM sessions WHERE tainted = 1"
            ).fetchone()
            return {
                "total": int(event_row["total"]),
                "allowed": int(event_row["allowed"]),
                "blocked": int(event_row["blocked"]),
                "ask_total": int(event_row["ask_total"]),
                "awaiting_approval": int(awaiting_row["cnt"]),
                "approved_actions": int(approved_row["cnt"]),
                "rejected_expired_stale": int(rejected_row["cnt"]),
                "execution_failures": int(failures_row["cnt"]),
                "tainted_sessions": int(tainted_row["cnt"]),
            }
        finally:
            conn.close()

    def list_events(
        self,
        after_id: int = 0,
        limit: int = 100,
        *,
        session_id: str | None = None,
        decision: str | None = None,
        source: str | None = None,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        safe_after_id = max(0, int(after_id))
        safe_limit = max(1, min(int(limit), 500))
        clauses = ["e.id > ?"]
        params: list[Any] = [safe_after_id]
        if session_id:
            clauses.append("e.session_id = ?")
            params.append(session_id)
        if decision:
            clauses.append("e.decision = ?")
            params.append(decision.upper())
        if source:
            clauses.append("e.source = ?")
            params.append(source)
        if search:
            like = f"%{search.strip()}%"
            clauses.append(
                "(e.tool LIKE ? OR e.target_sanitized LIKE ? OR e.rule_id LIKE ? "
                "OR e.reason LIKE ? OR e.session_id LIKE ?)"
            )
            params.extend([like, like, like, like, like])
        where_sql = " AND ".join(clauses)
        params.append(safe_limit)

        conn = self._get_ro_conn()
        try:
            rows = conn.execute(
                f"""
                SELECT
                    e.id,
                    e.ts_utc,
                    e.session_id,
                    e.source,
                    e.tool,
                    e.target_sanitized,
                    e.decision,
                    e.rule_id,
                    e.reason,
                    e.tainted,
                    e.args_digest,
                    e.prev_hash,
                    e.row_hash,
                    s.mode AS session_mode,
                    s.taint_source AS session_taint_source,
                    p.proposal_id,
                    p.action AS proposal_action,
                    p.rel_path AS proposal_rel_path,
                    p.status AS proposal_status,
                    p.expires_ts AS proposal_expires_ts,
                    COALESCE(ae.status, p.status, 'NOT_REQUIRED') AS approval_status,
                    ae.resolver AS approval_resolver,
                    ae.ts_utc AS approval_ts,
                    COALESCE(o.execution, 'NOT_EXECUTED') AS execution,
                    o.detail_sanitized AS execution_detail,
                    o.sha256_before AS sha256_before,
                    o.sha256_after AS sha256_after,
                    o.ts_utc AS outcome_ts
                FROM events e
                LEFT JOIN sessions s ON s.session_id = e.session_id
                LEFT JOIN proposals p ON p.event_id = e.id
                LEFT JOIN approval_events ae ON ae.id = (
                    SELECT ae2.id FROM approval_events ae2
                    WHERE ae2.event_id = e.id
                    ORDER BY ae2.id DESC
                    LIMIT 1
                )
                LEFT JOIN outcomes o ON o.id = (
                    SELECT o2.id FROM outcomes o2
                    WHERE o2.event_id = e.id
                    ORDER BY o2.id DESC
                    LIMIT 1
                )
                WHERE {where_sql}
                ORDER BY e.id DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def get_event_detail(self, event_id: int) -> dict[str, Any] | None:
        conn = self._get_ro_conn()
        try:
            event_row = conn.execute(
                "SELECT * FROM events WHERE id = ?",
                (int(event_id),),
            ).fetchone()
            if event_row is None:
                return None

            session_row = conn.execute(
                "SELECT session_id, mode, workspace, tainted, taint_source, delete_proposals FROM sessions WHERE session_id = ?",
                (event_row["session_id"],),
            ).fetchone()

            proposal_row = conn.execute(
                "SELECT * FROM proposals WHERE event_id = ? ORDER BY created_ts DESC LIMIT 1",
                (int(event_id),),
            ).fetchone()

            approval_rows = conn.execute(
                "SELECT * FROM approval_events WHERE event_id = ? ORDER BY id DESC",
                (int(event_id),),
            ).fetchall()

            outcome_row = conn.execute(
                "SELECT * FROM outcomes WHERE event_id = ? ORDER BY id DESC LIMIT 1",
                (int(event_id),),
            ).fetchone()

            latest_approval = dict(approval_rows[0]) if approval_rows else None
            proposal = dict(proposal_row) if proposal_row else None
            outcome = dict(outcome_row) if outcome_row else None
            session = dict(session_row) if session_row else None

            approval_status = (
                latest_approval["status"]
                if latest_approval
                else (proposal["status"] if proposal else "NOT_REQUIRED")
            )
            execution_status = outcome["execution"] if outcome else "NOT_EXECUTED"

            detail = dict(event_row)
            detail.update(
                {
                    "approval_status": approval_status,
                    "execution": execution_status,
                    "session": session,
                    "proposal": proposal,
                    "latest_approval": latest_approval,
                    "approval_history": [dict(r) for r in approval_rows],
                    "outcome": outcome,
                }
            )
            return detail
        finally:
            conn.close()

    def verify_hash_chain(self) -> dict[str, Any]:
        conn = self._get_ro_conn()
        try:
            rows = conn.execute(
                """
                SELECT
                    id, ts_utc, session_id, source, tool, target_sanitized,
                    decision, rule_id, reason, tainted, args_digest,
                    prev_hash, row_hash
                FROM events
                ORDER BY id ASC
                """
            ).fetchall()

            expected_prev = GENESIS_HASH
            for row in rows:
                if row["prev_hash"] != expected_prev:
                    return {
                        "valid": False,
                        "checked_rows": len(rows),
                        "head_hash": expected_prev,
                        "broken_event_id": int(row["id"]),
                        "error": f"prev_hash mismatch at event id={row['id']}",
                    }
                expected_row_hash = _compute_row_hash(
                    prev_hash=row["prev_hash"],
                    ts_utc=row["ts_utc"],
                    session_id=row["session_id"],
                    source=row["source"],
                    tool=row["tool"],
                    target_sanitized=row["target_sanitized"],
                    decision=row["decision"],
                    rule_id=row["rule_id"],
                    reason=row["reason"],
                    tainted=int(row["tainted"]),
                    args_digest=row["args_digest"],
                )
                if row["row_hash"] != expected_row_hash:
                    return {
                        "valid": False,
                        "checked_rows": len(rows),
                        "head_hash": expected_prev,
                        "broken_event_id": int(row["id"]),
                        "error": f"row_hash mismatch at event id={row['id']}",
                    }
                expected_prev = row["row_hash"]

            return {
                "valid": True,
                "checked_rows": len(rows),
                "head_hash": expected_prev,
                "broken_event_id": None,
                "error": None,
            }
        finally:
            conn.close()


audit_db = AuditDB()
