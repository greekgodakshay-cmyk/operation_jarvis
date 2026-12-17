"""
Safe Demo Teardown Script for Operation JARVIS.

Reads .jarvis_run/*.pid files, verifies each PID is alive AND its process command
line matches the launched JARVIS service before terminating, and removes the PID
file only after verified termination (or when the PID is already dead).
Never terminates an unknown or unrecorded process.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent
RUN_DIR = PROJECT_ROOT / ".jarvis_run"


def _configure_utf8() -> None:
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _get_process_cmdline_psutil(pid: int) -> tuple[bool, list[str]]:
    import psutil

    if not psutil.pid_exists(pid):
        return False, []
    try:
        proc = psutil.Process(pid)
        if not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE:
            return False, []
        return True, [str(part) for part in (proc.cmdline() or [])]
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return False, []
    except psutil.AccessDenied:
        # Alive, but cmdline unreadable via psutil -> fall back to Win32_Process
        return True, []


def _get_process_cmdline_win32(pid: int) -> tuple[bool, list[str]]:
    if sys.platform != "win32":
        return False, []
    ps_cmd = (
        f"$p = Get-CimInstance Win32_Process -Filter \"ProcessId = {int(pid)}\"; "
        "if ($null -eq $p) { '' } else { $p.CommandLine }"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_cmd],
        shell=False,
        capture_output=True,
        text=True,
        timeout=5.0,
    )
    line = (proc.stdout or "").strip()
    if not line:
        return False, []
    return True, line.split()


def _inspect_process(pid: int) -> tuple[bool, list[str]]:
    try:
        alive, cmdline = _get_process_cmdline_psutil(pid)
        if alive and not cmdline:
            _, win_cmd = _get_process_cmdline_win32(pid)
            return True, win_cmd
        return alive, cmdline
    except ImportError:
        return _get_process_cmdline_win32(pid)


def _matches_expected_service(name: str, cmdline: list[str], metadata: dict[str, Any]) -> bool:
    joined = " ".join(cmdline).lower()
    if not joined:
        return False

    if name == "gateway":
        return "uvicorn" in joined and "api.app:app" in joined
    if name == "mock_attacker":
        return "mock_attacker.py" in joined

    markers = metadata.get("expected_markers") or []
    return bool(markers) and all(str(m).lower() in joined for m in markers)


def _terminate_pid(pid: int) -> bool:
    try:
        import psutil

        proc = psutil.Process(pid)
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
            return True
        except psutil.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3.0)
            return True
    except ImportError:
        if sys.platform == "win32":
            res = subprocess.run(
                ["taskkill", "/PID", str(int(pid)), "/T", "/F"],
                shell=False,
                capture_output=True,
                text=True,
                timeout=8.0,
            )
            return res.returncode == 0
        return False
    except Exception:
        return False


def stop_demo() -> int:
    _configure_utf8()
    if not RUN_DIR.exists():
        print("[INFO] No .jarvis_run directory found; nothing to stop.")
        return 0

    pid_files = sorted(RUN_DIR.glob("*.pid"))
    if not pid_files:
        print("[INFO] No .jarvis_run/*.pid files found; nothing to stop.")
        return 0

    had_error = False
    for pid_file in pid_files:
        try:
            metadata = json.loads(pid_file.read_text(encoding="utf-8"))
            pid = int(metadata["pid"])
            name = str(metadata.get("name") or pid_file.stem)
        except Exception as exc:
            print(f"[WARN] Invalid PID metadata in {pid_file.name} ({exc}); skipping without killing.")
            had_error = True
            continue

        alive, cmdline = _inspect_process(pid)
        if not alive:
            print(f"[INFO] {name} (pid={pid}) is already stopped; removing stale {pid_file.name}.")
            pid_file.unlink(missing_ok=True)
            continue

        if not _matches_expected_service(name, cmdline, metadata):
            print(
                f"[SKIP] Refusing to stop {name} (pid={pid}): live command line does not match "
                f"launched JARVIS service ({' '.join(cmdline) or '<unreadable>'})."
            )
            had_error = True
            continue

        if _terminate_pid(pid):
            still_alive, _ = _inspect_process(pid)
            if not still_alive:
                pid_file.unlink(missing_ok=True)
                print(f"[STOPPED] {name} (pid={pid}) verified stopped and {pid_file.name} removed.")
            else:
                print(f"[WARN] {name} (pid={pid}) still appears alive after stop attempt.")
                had_error = True
        else:
            print(f"[WARN] Failed to terminate {name} (pid={pid}).")
            had_error = True

    return 1 if had_error else 0


if __name__ == "__main__":
    raise SystemExit(stop_demo())
