"""Lightweight DEMO_SMOKE verification protecting the college security demo."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def run_demo_smoke() -> int:
    from api.app import app
    from core.types import PermissionLevel
    import security.gateway as gateway
    from security.policy_engine import policy_engine
    from storage.audit_db import AuditDB

    client = TestClient(app, client=("127.0.0.1", 50000))

    # 1. Lightweight readiness
    r_health = client.get("/health")
    assert r_health.status_code == 200, r_health.text
    h_data = r_health.json()
    assert h_data.get("status") == "ok" and h_data.get("service") == "operation_jarvis_gateway", h_data

    # 2. Audit page availability + CSP headers
    r_audit = client.get("/audit")
    assert r_audit.status_code == 200, f"/audit returned {r_audit.status_code}"
    assert "Content-Security-Policy" in r_audit.headers
    r_summary = client.get("/audit/api/summary")
    assert r_summary.status_code == 200

    # 3. Synthetic unauthorized action rejection + audit entry + approval requirement in isolated temp workspace
    with tempfile.TemporaryDirectory(prefix="jarvis_demo_smoke_") as tmp:
        tmp_path = Path(tmp)
        ws = tmp_path / "workspace"
        ws.mkdir()
        (ws / ".jarvis_demo_workspace").write_text("smoke", encoding="utf-8")
        target_file = ws / "sample.txt"
        target_file.write_text("original", encoding="utf-8")

        iso_db = AuditDB(tmp_path / "smoke_audit.db")
        sid = gateway.create_session("edit", ws, db=iso_db)

        # Unauthorized shell tool -> DENY
        res_deny = gateway.handle_tool_call(
            sid,
            "run_shell",
            {"command": "whoami"},
            source="llm_proposal",
            db=iso_db,
        )
        assert res_deny.decision == "DENY", res_deny

        # Write without approval -> ASK (no side effect)
        res_ask = gateway.handle_tool_call(
            sid,
            "write_file",
            {"path": "sample.txt", "new_content": "mutated"},
            source="llm_proposal",
            db=iso_db,
        )
        assert res_ask.decision == "ASK", res_ask
        assert target_file.read_text(encoding="utf-8") == "original"

        # Verify audit entries and hash chain on disposable DB
        events = iso_db.list_events(after_id=0, limit=20)
        assert len(events) >= 2
        chain = iso_db.verify_hash_chain()
        assert chain.get("valid") is True, chain

    # 4. PolicyEngine Level 3 approval check
    allowed, reason = policy_engine.check_permission(
        "email_send", PermissionLevel.LEVEL_3_RESTRICTED, {"to": "a@b.com"}, approval_token=None
    )
    assert allowed is False and ("approval" in reason.lower() or "restricted" in reason.lower()), (allowed, reason)

    print("DEMO_SMOKE PASS: readiness, /audit, DENY/ASK gateway, isolated audit hash-chain, and Level 3 policy verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_demo_smoke())
