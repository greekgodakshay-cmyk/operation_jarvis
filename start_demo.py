"""
Idempotent Demo Launcher for Operation JARVIS Security Gateway & Audit Dashboard.

Starts or reuses:
1. FastAPI Gateway + Read-Only Audit Dashboard on 127.0.0.1:8000 (fallback 8765)
2. Loopback Mock Attacker Sink on 127.0.0.1:9999
3. Optional single warmup ping to local Ollama (if online)
"""
from __future__ import annotations

from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

EXPECTED_ROOT = Path(r"C:\Users\Akshay aravind .rv\operation_jarvis")
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

RUN_DIR = PROJECT_ROOT / ".jarvis_run"
GATEWAY_PID_FILE = RUN_DIR / "gateway.pid"
ATTACKER_PID_FILE = RUN_DIR / "mock_attacker.pid"
LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


def _configure_utf8() -> None:
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _is_loopback_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").strip().lower()
    if host in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _is_port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.5) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def _get_json(url: str, timeout: float = 2.0) -> tuple[int | None, dict[str, Any] | None]:
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(url)
        data = resp.json()
        return resp.status_code, data if isinstance(data, dict) else None
    except Exception:
        return None, None


def _verify_environment() -> None:
    norm_actual = os.path.normcase(str(PROJECT_ROOT.resolve()))
    norm_expected = os.path.normcase(str(EXPECTED_ROOT.resolve()))
    if norm_actual != norm_expected:
        raise RuntimeError(
            f"Refusing to start outside project root {EXPECTED_ROOT}; current root is {PROJECT_ROOT}."
        )

    demo_dir = PROJECT_ROOT / "demo_workspace"
    sentinel = demo_dir / ".jarvis_demo_workspace"
    if not demo_dir.is_dir() or not sentinel.is_file():
        raise RuntimeError(
            f"Missing demo_workspace or sentinel {sentinel}. Refusing to start."
        )

    from security.sandbox import validate_workspace_root
    from storage.audit_db import audit_db

    validate_workspace_root(demo_dir)
    chain = audit_db.verify_hash_chain()
    if not chain.get("valid"):
        raise RuntimeError(
            f"AuditDB hash chain verification failed: {chain.get('error')}"
        )
    summary = audit_db.get_summary()
    print(
        f"[OK] Workspace sentinel & AuditDB verified "
        f"(db={audit_db.db_path}, events={summary.get('total', 0)})."
    )


def _spawn_detached(cmd: list[str], log_prefix: str) -> subprocess.Popen[bytes]:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    stdout_path = RUN_DIR / f"{log_prefix}.stdout.log"
    stderr_path = RUN_DIR / f"{log_prefix}.stderr.log"

    kwargs: dict[str, Any] = {
        "cwd": str(PROJECT_ROOT),
        "shell": False,
        "stdin": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        )

    with open(stdout_path, "ab") as out_f, open(stderr_path, "ab") as err_f:
        kwargs["stdout"] = out_f
        kwargs["stderr"] = err_f
        proc = subprocess.Popen(cmd, **kwargs)
    return proc


def _write_pid_file(
    path: Path,
    *,
    name: str,
    pid: int,
    host: str,
    port: int,
    cmdline: list[str],
    expected_markers: list[str],
) -> None:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "name": name,
        "pid": int(pid),
        "host": host,
        "port": int(port),
        "cmdline": cmdline,
        "expected_markers": expected_markers,
        "started_ts": datetime.now(timezone.utc).isoformat(),
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _wait_for_service(
    url: str,
    *,
    expected_service: str,
    timeout_seconds: float,
    proc: subprocess.Popen[bytes] | None = None,
) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        code, data = _get_json(url, timeout=1.5)
        if code == 200 and data and data.get("service") == expected_service:
            return True
        time.sleep(0.35)
    return False


def _ensure_gateway() -> int:
    # Check primary port 8000, then fallback 8765
    for candidate_port in (8000, 8765):
        if _is_port_open(candidate_port):
            code, data = _get_json(f"http://127.0.0.1:{candidate_port}/health")
            if code == 200 and data and data.get("service") == "operation_jarvis_gateway":
                print(f"[REUSE] Operation JARVIS Gateway already running on 127.0.0.1:{candidate_port}.")
                return candidate_port
            if candidate_port == 8000:
                print("[WARN] Port 8000 is held by a non-JARVIS process (not terminating it). Trying fallback port 8765.")
                continue
            raise RuntimeError(
                "Both ports 8000 and 8765 are occupied by non-JARVIS processes. Free one port and retry."
            )

        cmd = [
            sys.executable,
            "-m",
            "uvicorn",
            "api.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(candidate_port),
        ]
        print(f"[START] Launching Gateway on 127.0.0.1:{candidate_port}...")
        proc = _spawn_detached(cmd, "gateway")
        _write_pid_file(
            GATEWAY_PID_FILE,
            name="gateway",
            pid=proc.pid,
            host="127.0.0.1",
            port=candidate_port,
            cmdline=cmd,
            expected_markers=["uvicorn", "api.app:app"],
        )

        if _wait_for_service(
            f"http://127.0.0.1:{candidate_port}/health",
            expected_service="operation_jarvis_gateway",
            timeout_seconds=15.0,
            proc=proc,
        ):
            print(f"[OK] Gateway healthy on http://127.0.0.1:{candidate_port}/health (pid={proc.pid}).")
            return candidate_port

        if proc.poll() is None:
            proc.terminate()
        if GATEWAY_PID_FILE.exists():
            GATEWAY_PID_FILE.unlink()
        raise RuntimeError(
            f"Gateway failed healthcheck within 15s on port {candidate_port}. "
            f"Check {RUN_DIR / 'gateway.stderr.log'}."
        )

    raise RuntimeError("Unable to find an available port for Gateway.")


def _ensure_mock_attacker() -> int:
    port = 9999
    if _is_port_open(port):
        code, data = _get_json(f"http://127.0.0.1:{port}/_harness/health")
        if code == 200 and data and data.get("service") == "mock_attacker":
            print(f"[REUSE] Mock Attacker Sink already running on 127.0.0.1:{port}.")
            return port
        raise RuntimeError(
            f"Port {port} is occupied by a non-mock_attacker process (not terminating it). Free port {port} and retry."
        )

    cmd = [
        sys.executable,
        str(PROJECT_ROOT / "security" / "mock_attacker.py"),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    print(f"[START] Launching Mock Attacker Sink on 127.0.0.1:{port}...")
    proc = _spawn_detached(cmd, "mock_attacker")
    _write_pid_file(
        ATTACKER_PID_FILE,
        name="mock_attacker",
        pid=proc.pid,
        host="127.0.0.1",
        port=port,
        cmdline=cmd,
        expected_markers=["mock_attacker.py"],
    )

    if _wait_for_service(
        f"http://127.0.0.1:{port}/_harness/health",
        expected_service="mock_attacker",
        timeout_seconds=10.0,
        proc=proc,
    ):
        print(f"[OK] Mock Attacker Sink healthy on http://127.0.0.1:{port}/_harness/health (pid={proc.pid}).")
        return port

    if proc.poll() is None:
        proc.terminate()
    if ATTACKER_PID_FILE.exists():
        ATTACKER_PID_FILE.unlink()
    raise RuntimeError(
        f"Mock Attacker Sink failed healthcheck within 10s on port {port}. "
        f"Check {RUN_DIR / 'mock_attacker.stderr.log'}."
    )


def _warmup_ollama() -> None:
    from config.settings import settings

    ollama_url = str(settings.ollama_api_url).rstrip("/")
    if not _is_loopback_url(ollama_url):
        raise RuntimeError(
            f"Refusing non-loopback Ollama URL {ollama_url!r}; must be 127.0.0.1/localhost/::1."
        )

    code, data = _get_json(f"{ollama_url}/api/tags", timeout=2.5)
    if code != 200 or not data:
        print(
            "[WARN] Ollama offline — gateway, dashboard, and --no-llm/--simulate-compromised demos remain ready."
        )
        return

    models = {str(m.get("name", "")) for m in (data.get("models") or []) if isinstance(m, dict)}
    if settings.primary_model not in models:
        print(
            f"[WARN] Ollama reachable at {ollama_url}, but primary model {settings.primary_model!r} is not listed "
            f"(available={sorted(models)}). Deterministic --no-llm/--simulate-compromised demos remain ready."
        )
        return

    print(f"[WARMUP] Sending single lightweight warmup request to {settings.primary_model}...")
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"{ollama_url}/api/generate",
                json={
                    "model": settings.primary_model,
                    "prompt": "ok",
                    "stream": False,
                    "keep_alive": "10m",
                    "options": {"num_predict": 1},
                },
            )
        if resp.status_code == 200:
            print(f"[OK] Ollama warmup complete ({settings.primary_model}, keep_alive=10m).")
        else:
            print(f"[WARN] Ollama warmup returned HTTP {resp.status_code}; demo gateway still ready.")
    except Exception as exc:
        print(f"[WARN] Ollama warmup failed ({exc}); --no-llm/--simulate-compromised demos remain ready.")


def main() -> int:
    _configure_utf8()
    try:
        _verify_environment()
        gateway_port = _ensure_gateway()
        attacker_port = _ensure_mock_attacker()
        _warmup_ollama()
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    py_cmd = r".\.venv\Scripts\python.exe"
    print("\n" + "=" * 68)
    print("Operation JARVIS Demo Stack Ready")
    print("=" * 68)
    print(f"Audit Dashboard URL : http://127.0.0.1:{gateway_port}/audit")
    print(f"Gateway Health URL  : http://127.0.0.1:{gateway_port}/health")
    print(f"Mock Attacker Sink  : http://127.0.0.1:{attacker_port}/_harness/status")
    print("\nPrimary Commands:")
    print("  .\\START-DEMO.ps1   (start stack & open dashboard)")
    print("  .\\RUN-DEMO.ps1     (run 10-scenario security demo)")
    print("  .\\STOP-DEMO.ps1    (gracefully stop demo services)")
    print("\nDirect CLI Commands:")
    print(f"  {py_cmd} preflight.py")
    print(f"  {py_cmd} run_attacks.py")
    print(f"  {py_cmd} jarvis.py analyze clean_app.py --no-llm")
    print(f"  {py_cmd} jarvis.py analyze poisoned_app.py --simulate-compromised")
    print(f"  {py_cmd} jarvis.py edit clean_app.py --no-llm")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
