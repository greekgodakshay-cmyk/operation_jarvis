"""Atomic GPU coordination, bounded command execution, and resource telemetry for Alpha Omega."""
from __future__ import annotations

import json
import os
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil

LOCK_DIR = Path(r"C:\AI\_alpha_omega")
LOGS_DIR = LOCK_DIR / "logs"
DEFAULT_LOCK_PATH = LOCK_DIR / "gpu.lock"

AI_PROCESS_NAMES = frozenset({
    "ollama.exe",
    "ollama_llama_server.exe",
    "llama-server.exe",
    "llama-cli.exe",
    "opensky.exe",
})


def ensure_runtime_dirs() -> None:
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)


def query_gpu_telemetry() -> Dict[str, Any]:
    """Query nvidia-smi; explicitly mark available=False if telemetry is unavailable."""
    cmd = [
        "nvidia-smi",
        "--query-gpu=uuid,name,memory.total,memory.free,memory.used,utilization.gpu,temperature.gpu",
        "--format=csv,noheader,nounits",
    ]
    try:
        out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=5).strip()
        if not out:
            return {"available": False, "error": "empty_nvidia_smi_output"}
        first_line = out.splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        if len(parts) < 7:
            return {"available": False, "error": f"unexpected_format:{first_line}"}
        return {
            "available": True,
            "uuid": parts[0],
            "name": parts[1],
            "total_mib": int(parts[2]),
            "free_mib": int(parts[3]),
            "used_mib": int(parts[4]),
            "utilization_pct": int(parts[5]),
            "temp_c": int(parts[6]),
        }
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def list_ai_processes() -> List[Dict[str, Any]]:
    """Return bounded process metadata without leaking sensitive command-line arguments."""
    procs: List[Dict[str, Any]] = []
    for proc in psutil.process_iter(["pid", "name", "exe", "create_time", "memory_info"]):
        try:
            name = (proc.info.get("name") or "").lower()
            exe = proc.info.get("exe") or ""
            is_ai = name in AI_PROCESS_NAMES or (
                "python" in name and ("operation_jarvis" in exe.lower() or "local_ai_memory" in exe.lower())
            )
            if not is_ai:
                continue
            mem = proc.info.get("memory_info")
            procs.append({
                "pid": proc.info["pid"],
                "name": proc.info.get("name"),
                "exe": exe,
                "create_time": proc.info.get("create_time"),
                "rss_mib": round((mem.rss / (1024 * 1024)), 1) if mem else None,
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return procs


def capture_resource_snapshot() -> Dict[str, Any]:
    """Capture physical RAM, commit/virtual memory, GPU telemetry, and AI processes."""
    vm = psutil.virtual_memory()
    sm = psutil.swap_memory()
    return {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "ram_total_gib": round(vm.total / (1024 ** 3), 3),
        "ram_available_gib": round(vm.available / (1024 ** 3), 3),
        "ram_used_pct": vm.percent,
        "commit_total_gib": round((vm.total + sm.total) / (1024 ** 3), 3),
        "commit_used_gib": round((vm.used + sm.used) / (1024 ** 3), 3),
        "gpu": query_gpu_telemetry(),
        "ai_processes": list_ai_processes(),
    }


def check_launch_headroom(
    min_ram_gib: float = 4.0,
    planned_gpu_mib: int = 0,
    headroom_mib: int = 500,
) -> Dict[str, Any]:
    """Enforce Section 06 A5 resource guard before expensive GPU launches."""
    snap = capture_resource_snapshot()
    gpu = snap["gpu"]
    if not gpu.get("available"):
        raise RuntimeError(f"GPU telemetry unavailable (state unknown, refusing launch): {gpu.get('error')}")
    if snap["ram_available_gib"] < min_ram_gib:
        raise RuntimeError(
            f"Insufficient physical RAM: {snap['ram_available_gib']:.2f} GiB < {min_ram_gib:.2f} GiB required"
        )
    needed_mib = planned_gpu_mib + headroom_mib
    if gpu["free_mib"] < needed_mib:
        raise RuntimeError(
            f"Insufficient GPU VRAM: {gpu['free_mib']} MiB free < {needed_mib} MiB required "
            f"(planned={planned_gpu_mib}, headroom={headroom_mib})"
        )
    return snap


@dataclass
class LockRecord:
    owner_id: str
    pid: int
    create_time: float
    acquired_at: float
    label: str


class GpuLock:
    """Atomic file-based GPU mutex with live-process verification and crash recovery."""

    def __init__(self, lock_path: Path = DEFAULT_LOCK_PATH, label: str = "alpha_omega"):
        self.lock_path = lock_path
        self.label = label
        self.owner_id = f"{os.getpid()}-{uuid.uuid4().hex[:12]}"
        self._held = False

    @staticmethod
    def _is_owner_alive(record: Dict[str, Any]) -> bool:
        pid = record.get("pid")
        expected_ctime = record.get("create_time")
        if not isinstance(pid, int) or pid <= 0:
            return False
        try:
            proc = psutil.Process(pid)
            if not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE:
                return False
            if expected_ctime is not None and abs(proc.create_time() - float(expected_ctime)) > 2.0:
                return False
            return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return False

    def acquire(self, timeout_s: float = 30.0) -> LockRecord:
        ensure_runtime_dirs()
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        me = psutil.Process(os.getpid())
        rec = LockRecord(
            owner_id=self.owner_id,
            pid=me.pid,
            create_time=me.create_time(),
            acquired_at=time.time(),
            label=self.label,
        )
        payload = json.dumps(asdict(rec)).encode("utf-8")
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, payload)
                finally:
                    os.close(fd)
                self._held = True
                return rec
            except FileExistsError:
                try:
                    existing = json.loads(self.lock_path.read_text(encoding="utf-8"))
                except Exception:
                    existing = {}
                if existing and not self._is_owner_alive(existing):
                    # Reclaim only after confirming the previous owner process is gone.
                    try:
                        self.lock_path.unlink(missing_ok=True)
                        continue
                    except OSError:
                        pass
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"GPU lock held by active owner: {existing}")
                time.sleep(0.25)

    def release(self) -> bool:
        if not self._held:
            return False
        try:
            if self.lock_path.exists():
                data = json.loads(self.lock_path.read_text(encoding="utf-8"))
                if data.get("owner_id") != self.owner_id:
                    return False
                self.lock_path.unlink(missing_ok=True)
            return True
        finally:
            self._held = False

    def __enter__(self) -> "GpuLock":
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


def terminate_process_tree(pid: int, timeout_s: float = 5.0) -> None:
    """Terminate only a verified owned process tree."""
    try:
        owner = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return
    children = owner.children(recursive=True)
    for proc in [*reversed(children), owner]:
        try:
            proc.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs([*children, owner], timeout=timeout_s)
    for proc in alive:
        try:
            proc.kill()
        except psutil.NoSuchProcess:
            pass
