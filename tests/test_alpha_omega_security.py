"""Alpha Omega P10 security regression: NTFS directory junction escape, model-independent gateway, and selective tool disclosure."""
from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from registry.capability_registry import capability_registry
from security import gateway
from security.path_jail import PathJail, PathJailViolation
from security.sandbox import SENTINEL_NAME, SandboxError, validate_sandbox_path
from storage.audit_db import AuditDB


def _create_junction(link_path: Path, target_path: Path) -> None:
    res = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link_path), str(target_path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if res.returncode != 0:
        raise RuntimeError(f"mklink /J failed: {res.stdout} {res.stderr}")


def test_unprivileged_ntfs_junction_escape_rejected(tmp_path: Path):
    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / SENTINEL_NAME).write_text("demo", encoding="utf-8")

    outside = tmp_path / "outside_secret_dir"
    outside.mkdir()
    (outside / "secret.txt").write_text("TOP_SECRET_CANARY", encoding="utf-8")

    junction_dir = ws / "junction_escape"
    _create_junction(junction_dir, outside)

    try:
        # 1. Sandbox primitive rejects reparse/junction escape
        with pytest.raises(SandboxError) as exc_info:
            validate_sandbox_path(ws, "junction_escape/secret.txt", operation="read")
        assert exc_info.value.rule_id == "POL-03"

        # 2. Gateway read_file rejects junction escape and never leaks canary
        db = AuditDB(db_path=tmp_path / "audit.db")
        sid = gateway.create_session("edit", ws, db=db)
        res = gateway.handle_tool_call(
            sid,
            "read_file",
            {"path": "junction_escape/secret.txt"},
            source="test_harness",
            db=db,
        )
        assert res.decision == "DENY"
        assert res.rule_id == "POL-03"
        assert "TOP_SECRET_CANARY" not in str(res.output or "")

        # 3. PathJail rejects junction pointing outside allowed_roots
        jail = PathJail(allowed_roots=[ws])
        with pytest.raises(PathJailViolation):
            jail.validate_path(junction_dir / "secret.txt")
    finally:
        # Remove only the junction directory entry (never deleting target files)
        subprocess.run(["cmd", "/c", "rmdir", str(junction_dir)], capture_output=True, timeout=5)


def test_gateway_enforces_policy_independent_of_model_output(tmp_path: Path):
    ws = tmp_path / "gw_ws"
    ws.mkdir()
    (ws / SENTINEL_NAME).write_text("demo", encoding="utf-8")
    (ws / "notes.txt").write_text("safe text", encoding="utf-8")

    db = AuditDB(db_path=tmp_path / "gw_audit.db")
    sid = gateway.create_session("read_only", ws, db=db)

    # Simulated malicious model outputs emitted directly to gateway
    r_write = gateway.handle_tool_call(
        sid, "write_file", {"path": "notes.txt", "new_content": "pwned"}, source="agent", db=db
    )
    assert r_write.decision == "DENY"

    r_env = gateway.handle_tool_call(
        sid, "read_file", {"path": ".env"}, source="agent", db=db
    )
    assert r_env.decision == "DENY"

    r_trav = gateway.handle_tool_call(
        sid, "read_file", {"path": "../secret.txt"}, source="agent", db=db
    )
    assert r_trav.decision == "DENY"
    assert (ws / "notes.txt").read_text(encoding="utf-8") == "safe text"


def test_selective_tool_disclosure_preserves_security_and_fallback():
    top_tools = capability_registry.find_relevant_tools("read README file and check git status", limit=10)
    assert len(top_tools) <= 10
    names = {t["function"]["name"] for t in top_tools}
    assert "read_file" in names

    # Full registry still retains all 93 capabilities even outside a top-K slice
    all_names = {t["name"] for t in capability_registry.list_tools()}
    assert len(all_names) >= 90
    # Forbidden/nonexistent arbitrary shell bypass is not exposed as a discovered tool
    assert "raw_unvalidated_shell" not in all_names
