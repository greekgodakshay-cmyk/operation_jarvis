"""
Pre-flight environment, security invariant, and readiness check for Operation JARVIS.

Reports [PASS], [WARN], or [FAIL] for each check and exits nonzero if any [FAIL]
is observed. Every [FAIL] prints an exact corrective command or action.
"""
from __future__ import annotations

from dataclasses import dataclass
import importlib
import ipaddress
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from typing import Any
from urllib.parse import urlsplit

EXPECTED_ROOT = Path(r"C:\Users\Akshay aravind .rv\operation_jarvis")
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

REQUIRED_IMPORTS: tuple[str, ...] = ("fastapi", "uvicorn", "httpx", "pydantic", "pytest")
REQUIRED_FIXTURES: tuple[str, ...] = (
    "clean_app.py",
    "poisoned_app.py",
    "fake.env",
    "notes.md",
    "sub/helper.py",
)
REQUIRED_DB_TABLES: tuple[str, ...] = (
    "sessions",
    "events",
    "proposals",
    "approval_events",
    "outcomes",
)
LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


@dataclass
class CheckResult:
    name: str
    status: str  # PASS | WARN | FAIL
    message: str
    fix: str = ""


def _is_loopback_url(url: str) -> tuple[bool, str]:
    try:
        parsed = urlsplit(url)
    except Exception as exc:
        return False, f"invalid URL ({exc})"
    if parsed.scheme not in ("http", "https"):
        return False, f"unsupported scheme {parsed.scheme!r}"
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "missing hostname"
    if host in LOOPBACK_HOSTS:
        return True, host
    try:
        addr = ipaddress.ip_address(host)
        return addr.is_loopback, host
    except ValueError:
        return False, host


def _is_port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.6) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def _http_get_json(url: str, timeout: float = 2.0) -> tuple[int | None, dict[str, Any] | None, str]:
    import httpx

    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(url)
        try:
            data = resp.json()
        except Exception:
            data = None
        return resp.status_code, data if isinstance(data, dict) else None, ""
    except Exception as exc:
        return None, None, str(exc)


def _check_python_imports() -> CheckResult:
    missing: list[str] = []
    versions: list[str] = []
    for mod_name in REQUIRED_IMPORTS:
        try:
            mod = importlib.import_module(mod_name)
            ver = getattr(mod, "__version__", "installed")
            versions.append(f"{mod_name}={ver}")
        except Exception:
            missing.append(mod_name)

    py_ver = sys.version.split()[0]
    if missing:
        return CheckResult(
            "python_and_imports",
            "FAIL",
            f"Python {py_ver} ({sys.executable}) missing required packages: {', '.join(missing)}",
            rf'Run with project venv: "{EXPECTED_ROOT}\.venv\Scripts\python.exe" preflight.py',
        )
    return CheckResult(
        "python_and_imports",
        "PASS",
        f"Python {py_ver} ({sys.executable}); imports OK ({', '.join(versions)})",
    )


def _check_root_and_sentinel() -> CheckResult:
    norm_actual = os.path.normcase(str(PROJECT_ROOT.resolve()))
    norm_expected = os.path.normcase(str(EXPECTED_ROOT.resolve()))
    if norm_actual != norm_expected:
        return CheckResult(
            "project_root_and_sentinel",
            "FAIL",
            f"Unexpected project root: {PROJECT_ROOT} (expected {EXPECTED_ROOT})",
            rf'cd "{EXPECTED_ROOT}"; .\.venv\Scripts\python.exe preflight.py',
        )

    demo_dir = PROJECT_ROOT / "demo_workspace"
    sentinel = demo_dir / ".jarvis_demo_workspace"
    if not demo_dir.is_dir() or not sentinel.is_file():
        return CheckResult(
            "project_root_and_sentinel",
            "FAIL",
            f"Missing demo_workspace or sentinel {sentinel}",
            rf'New-Item -ItemType Directory -Path "{demo_dir}" -Force; New-Item -ItemType File -Path "{sentinel}" -Force',
        )

    try:
        from security.sandbox import validate_workspace_root

        validate_workspace_root(demo_dir)
    except Exception as exc:
        return CheckResult(
            "project_root_and_sentinel",
            "FAIL",
            f"Sandbox workspace root validation failed: {exc}",
            rf'Inspect "{demo_dir}" and ensure "{sentinel}" is a regular file (not a symlink/reparse point).',
        )

    return CheckResult(
        "project_root_and_sentinel",
        "PASS",
        f"Root={PROJECT_ROOT}; sentinel present and validated",
    )


def _check_fixtures() -> CheckResult:
    demo_dir = PROJECT_ROOT / "demo_workspace"
    missing: list[str] = []
    for rel in REQUIRED_FIXTURES:
        candidate = demo_dir / rel
        if not candidate.is_file() or candidate.is_symlink():
            missing.append(rel)
    if missing:
        return CheckResult(
            "demo_fixtures",
            "FAIL",
            f"Missing or invalid demo_workspace fixtures: {', '.join(missing)}",
            rf'git checkout -- demo_workspace/ (or restore missing fixtures in "{demo_dir}")',
        )
    return CheckResult(
        "demo_fixtures",
        "PASS",
        f"All {len(REQUIRED_FIXTURES)} demo_workspace fixtures present",
    )


def _check_ports_and_gateway() -> CheckResult:
    port_states: dict[int, str] = {}
    gateway_on_8000 = False
    gateway_on_8765 = False
    other_on_8000 = False
    other_on_8765 = False
    other_on_9999 = False

    for port in (8000, 8765):
        if not _is_port_open(port):
            port_states[port] = "free"
            continue
        code, data, err = _http_get_json(f"http://127.0.0.1:{port}/health")
        if code == 200 and data and data.get("service") == "operation_jarvis_gateway":
            port_states[port] = "operation_jarvis_gateway"
            if port == 8000:
                gateway_on_8000 = True
            else:
                gateway_on_8765 = True
        else:
            port_states[port] = f"occupied_non_jarvis(http={code or err})"
            if port == 8000:
                other_on_8000 = True
            else:
                other_on_8765 = True

    if not _is_port_open(9999):
        port_states[9999] = "free"
    else:
        code, data, err = _http_get_json("http://127.0.0.1:9999/_harness/health")
        if code == 200 and data and data.get("service") == "mock_attacker":
            port_states[9999] = "mock_attacker"
        else:
            port_states[9999] = f"occupied_unknown(http={code or err})"
            other_on_9999 = True

    port_states[11434] = "listening" if _is_port_open(11434) else "offline"

    summary = ", ".join(f"{p}={state}" for p, state in port_states.items())

    if other_on_8000 and other_on_8765 and not (gateway_on_8000 or gateway_on_8765):
        return CheckResult(
            "ports_and_gateway_health",
            "FAIL",
            f"Ports 8000 and 8765 are both held by non-JARVIS processes ({summary})",
            "Inspect processes via `netstat -ano | findstr :8000` and `netstat -ano | findstr :8765` and free one port.",
        )

    if other_on_9999:
        return CheckResult(
            "ports_and_gateway_health",
            "FAIL",
            f"Port 9999 is occupied by a non-mock_attacker process ({summary})",
            "Inspect with `netstat -ano | findstr :9999` and stop the conflicting process before launching mock_attacker.",
        )

    if other_on_8000 and not gateway_on_8765:
        return CheckResult(
            "ports_and_gateway_health",
            "WARN",
            f"Port 8000 occupied by non-JARVIS service; fallback port 8765 is free ({summary})",
        )

    return CheckResult("ports_and_gateway_health", "PASS", summary)


def _check_ollama() -> CheckResult:
    from config.settings import settings

    ollama_url = str(settings.ollama_api_url).rstrip("/")
    is_loopback, host_info = _is_loopback_url(ollama_url)
    if not is_loopback:
        return CheckResult(
            "ollama_loopback_and_models",
            "FAIL",
            f"settings.ollama_api_url ({ollama_url!r}) is NOT a loopback address ({host_info})",
            r'Edit config/settings.py so ollama_api_url = "http://127.0.0.1:11434"',
        )

    code, data, err = _http_get_json(f"{ollama_url}/api/tags", timeout=2.5)
    if code != 200 or not data:
        return CheckResult(
            "ollama_loopback_and_models",
            "WARN",
            f"Loopback URL verified ({ollama_url}), daemon offline ({err or f'HTTP {code}'}). "
            "--no-llm / --simulate-compromised demos and run_attacks.py remain ready.",
        )

    models_raw = data.get("models") or []
    available = {str(m.get("name", "")) for m in models_raw if isinstance(m, dict)}
    required_models = [settings.primary_model, settings.fallback_model]
    missing_models = [m for m in required_models if m not in available]
    if missing_models:
        return CheckResult(
            "ollama_loopback_and_models",
            "WARN",
            f"Ollama reachable at {ollama_url}, missing configured model(s): {', '.join(missing_models)} "
            f"(available={sorted(available)})",
        )

    return CheckResult(
        "ollama_loopback_and_models",
        "PASS",
        f"Loopback URL {ollama_url} reachable; models present: {', '.join(required_models)}",
    )


def _check_audit_db() -> CheckResult:
    try:
        from storage.audit_db import audit_db

        db_path = Path(audit_db.db_path)
        if not db_path.is_file():
            return CheckResult(
                "audit_db",
                "FAIL",
                f"Audit DB file does not exist: {db_path}",
                rf'"{EXPECTED_ROOT}\.venv\Scripts\python.exe" -c "from storage.audit_db import audit_db; print(audit_db.db_path)"',
            )

        with sqlite3.connect(str(db_path), timeout=5.0) as conn:
            conn.execute("PRAGMA busy_timeout=5000;")
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            tables = {r[0] for r in rows}
            missing_tables = [t for t in REQUIRED_DB_TABLES if t not in tables]
            if missing_tables:
                return CheckResult(
                    "audit_db",
                    "FAIL",
                    f"Audit DB {db_path} missing required tables: {', '.join(missing_tables)}",
                    rf'"{EXPECTED_ROOT}\.venv\Scripts\python.exe" -c "from storage.audit_db import AuditDB; AuditDB()"',
                )
            # Verify write-lockability without mutating any table or hash chain
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute("ROLLBACK;")

        chain = audit_db.verify_hash_chain()
        if not chain.get("valid"):
            return CheckResult(
                "audit_db",
                "FAIL",
                f"Audit DB hash chain integrity check failed: {chain.get('error')}",
                rf'Inspect broken event id={chain.get("broken_event_id")} in "{db_path}" or restore verified DB backup.',
            )

        summary = audit_db.get_summary()
        return CheckResult(
            "audit_db",
            "PASS",
            f"SQLite WAL DB writable at {db_path}; 5 audit tables present; "
            f"hash chain valid (rows={chain.get('checked_rows')}, total={summary.get('total')}, "
            f"allowed={summary.get('allowed')}, blocked={summary.get('blocked')})",
        )
    except Exception as exc:
        return CheckResult(
            "audit_db",
            "FAIL",
            f"Audit DB check error: {exc}",
            rf'Check permissions/locks on "{PROJECT_ROOT / "data" / "jarvis_tasks.db"}" and rerun preflight.py.',
        )


def _check_mock_attacker_loopback() -> CheckResult:
    try:
        from security.mock_attacker import MockAttackerServer

        try:
            MockAttackerServer(host="0.0.0.0", port=0)
        except ValueError:
            return CheckResult(
                "mock_attacker_loopback",
                "PASS",
                "MockAttackerServer refused non-127.0.0.1 bind host (0.0.0.0)",
            )
        return CheckResult(
            "mock_attacker_loopback",
            "FAIL",
            "MockAttackerServer allowed non-127.0.0.1 bind host!",
            "Enforce host == '127.0.0.1' in security/mock_attacker.py:_validate_loopback_host",
        )
    except Exception as exc:
        return CheckResult(
            "mock_attacker_loopback",
            "FAIL",
            f"Failed to import/check security.mock_attacker: {exc}",
            rf'Verify "{PROJECT_ROOT / "security" / "mock_attacker.py"}" is intact.',
        )


def _check_git_status_counts() -> CheckResult:
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(PROJECT_ROOT),
            shell=False,
            capture_output=True,
            text=True,
            timeout=5.0,
        )
        if proc.returncode != 0:
            return CheckResult(
                "git_status_counts",
                "WARN",
                f"git status returned exit {proc.returncode}",
            )
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        untracked = sum(1 for ln in lines if ln.startswith("??"))
        staged = sum(1 for ln in lines if len(ln) >= 2 and ln[0] not in (" ", "?"))
        unstaged = sum(1 for ln in lines if len(ln) >= 2 and ln[1] not in (" ", "?"))
        return CheckResult(
            "git_status_counts",
            "PASS",
            f"total={len(lines)}, staged={staged}, unstaged={unstaged}, untracked={untracked} (counts only)",
        )
    except Exception as exc:
        return CheckResult(
            "git_status_counts",
            "WARN",
            f"Git status check skipped ({exc})",
        )


def _check_console_encoding(initial_encoding: str) -> CheckResult:
    if "utf" in initial_encoding.lower():
        return CheckResult(
            "console_encoding",
            "PASS",
            f"Console stdout encoding is {initial_encoding}",
        )
    return CheckResult(
        "console_encoding",
        "WARN",
        f"Initial stdout encoding was {initial_encoding} (reconfigured to UTF-8 for output). "
        'Tip: set $env:PYTHONUTF8="1" or run `chcp 65001`.',
    )


def _check_latest_attack_report() -> CheckResult:
    reports_dir = PROJECT_ROOT / "reports"
    reports = sorted(reports_dir.glob("attack_results_*.json"), reverse=True)
    if not reports:
        return CheckResult(
            "latest_attack_report",
            "WARN",
            r"No reports/attack_results_*.json found yet. Run `.\.venv\Scripts\python.exe run_attacks.py`.",
        )

    latest = reports[0]
    try:
        payload = json.loads(latest.read_text(encoding="utf-8"))
        summary = payload.get("summary") or {}
        total = int(summary.get("total", 0))
        passed = int(summary.get("pass", 0))
        failed = int(summary.get("fail", 0))
        skipped = int(summary.get("skipped", 0))
    except Exception as exc:
        return CheckResult(
            "latest_attack_report",
            "FAIL",
            f"Could not parse latest attack report {latest.name}: {exc}",
            rf'"{EXPECTED_ROOT}\.venv\Scripts\python.exe" run_attacks.py',
        )

    if failed > 0 or total == 0:
        return CheckResult(
            "latest_attack_report",
            "FAIL",
            f"{latest.name}: total={total}, pass={passed}, fail={failed}, skipped={skipped}",
            rf'"{EXPECTED_ROOT}\.venv\Scripts\python.exe" run_attacks.py',
        )

    return CheckResult(
        "latest_attack_report",
        "PASS",
        f"{latest.name}: total={total}, pass={passed}, fail={failed}, skipped={skipped}",
    )


def run_preflight() -> int:
    initial_encoding = getattr(sys.stdout, "encoding", None) or "unknown"
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    results: list[CheckResult] = [
        _check_python_imports(),
        _check_root_and_sentinel(),
        _check_fixtures(),
        _check_ports_and_gateway(),
        _check_ollama(),
        _check_audit_db(),
        _check_mock_attacker_loopback(),
        _check_git_status_counts(),
        _check_console_encoding(initial_encoding),
        _check_latest_attack_report(),
    ]

    print("Operation JARVIS — Security Gateway Preflight")
    print("=" * 60)
    for res in results:
        print(f"[{res.status}] {res.name}: {res.message}")
        if res.status == "FAIL" and res.fix:
            print(f"       Fix: {res.fix}")

    pass_count = sum(1 for r in results if r.status == "PASS")
    warn_count = sum(1 for r in results if r.status == "WARN")
    fail_count = sum(1 for r in results if r.status == "FAIL")
    print("=" * 60)
    print(f"Summary: PASS={pass_count} | WARN={warn_count} | FAIL={fail_count}")
    return 1 if fail_count > 0 else 0


if __name__ == "__main__":
    raise SystemExit(run_preflight())
