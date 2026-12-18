"""Live production startup (R47) & lifecycle (R49: S1, S2, S3, S4, S5, S7) verifier."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
START_PS1 = REPO_ROOT / "JARVIS-START.ps1"
STOP_PS1 = REPO_ROOT / "JARVIS-STOP.ps1"
OUT_EVIDENCE = REPO_ROOT / "docs" / "alpha_omega" / "evidence" / "production_lifecycle.json"


def run_ps_script(script_path: Path, args: list[str] | None = None, timeout: int = 60) -> dict:
    t0 = time.perf_counter()
    log_path = REPO_ROOT / "logs" / "_alpha_omega_ps_tmp.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path)] + (args or [])
    with open(log_path, "w", encoding="utf-8") as lf:
        res = subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            stdin=subprocess.DEVNULL,
            stdout=lf,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
    text = log_path.read_text(encoding="utf-8", errors="replace")
    try:
        log_path.unlink(missing_ok=True)
    except Exception:
        pass
    return {
        "rc": res.returncode,
        "elapsed_s": round(time.perf_counter() - t0, 3),
        "stdout_tail": "\n".join(text.strip().splitlines()[-10:]),
    }


def snapshot_state() -> dict:
    ps = (
        "$p8000 = @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique); "
        "$p11434 = @(Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique); "
        "$gpu = & nvidia-smi --query-gpu=memory.used,memory.free --format=csv,noheader,nounits 2>$null; "
        "$os = Get-CimInstance Win32_OperatingSystem; "
        "[pscustomobject]@{port8000_pids=$p8000; port11434_pids=$p11434; gpu=$gpu; free_ram_gib=[math]::Round($os.FreePhysicalMemory/1MB,3)} | ConvertTo-Json -Compress"
    )
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=15)
    data = json.loads(res.stdout.strip())
    # Normalize single-int vs list from ConvertTo-Json
    for k in ("port8000_pids", "port11434_pids"):
        val = data.get(k)
        if val is None:
            data[k] = []
        elif isinstance(val, int):
            data[k] = [val]
    return data


def probe_health() -> dict:
    t0 = time.perf_counter()
    try:
        r = httpx.get("http://127.0.0.1:8000/health", timeout=3.0)
        return {
            "ok": r.status_code == 200 and r.json().get("service") == "operation_jarvis_gateway",
            "status_code": r.status_code,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "body": r.json(),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def main() -> int:
    # Start from clean offline baseline
    run_ps_script(STOP_PS1)
    baseline = snapshot_state()

    # S7: Controlled dependency failure (missing ollama executable)
    s7_fail = run_ps_script(
        START_PS1,
        ["-NonInteractive", "-SkipTailscale", "-HealthTimeoutSec", "5", "-OllamaExeOverride", r"C:\nonexistent_alpha_omega\ollama.exe"],
    )
    s7_state = snapshot_state()

    # S1 / R47: Cold startup (and recovery after S7)
    s1 = run_ps_script(START_PS1, ["-NonInteractive", "-SkipTailscale"])
    s1_state = snapshot_state()
    s1_health = probe_health()

    # S3: Repeated startup (idempotent, same PIDs, no duplicates)
    s3 = run_ps_script(START_PS1, ["-NonInteractive", "-SkipTailscale"])
    s3_state = snapshot_state()
    s3_health = probe_health()

    # S2: Warm startup (Ollama stays alive, stop only port 8000 backend, re-run start script)
    for pid in s3_state["port8000_pids"]:
        subprocess.run(["powershell", "-NoProfile", "-Command", f"Stop-Process -Id {pid} -Force"], stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
    time.sleep(0.8)
    s2 = run_ps_script(START_PS1, ["-NonInteractive", "-SkipTailscale"])
    s2_state = snapshot_state()
    s2_health = probe_health()

    # S4: Normal shutdown
    s4 = run_ps_script(STOP_PS1)
    s4_state = snapshot_state()

    # S5: Repeated shutdown (safe no-op)
    s5 = run_ps_script(STOP_PS1)
    s5_state = snapshot_state()

    checks = {
        "s7_failure_detected": s7_fail["rc"] != 0 and len(s7_state["port8000_pids"]) == 0,
        "s1_cold_startup_ok": s1["rc"] == 0 and len(s1_state["port8000_pids"]) == 1 and len(s1_state["port11434_pids"]) == 1 and s1_health["ok"],
        "s3_repeated_idempotent": (
            s3["rc"] == 0
            and s3_state["port8000_pids"] == s1_state["port8000_pids"]
            and s3_state["port11434_pids"] == s1_state["port11434_pids"]
            and s3_health["ok"]
        ),
        "s2_warm_reused_ollama": (
            s2["rc"] == 0
            and s2_state["port11434_pids"] == s3_state["port11434_pids"]
            and len(s2_state["port8000_pids"]) == 1
            and s2_health["ok"]
        ),
        "s4_clean_shutdown": s4["rc"] == 0 and len(s4_state["port8000_pids"]) == 0 and len(s4_state["port11434_pids"]) == 0,
        "s5_repeated_shutdown_noop": s5["rc"] == 0 and len(s5_state["port8000_pids"]) == 0 and len(s5_state["port11434_pids"]) == 0,
    }
    checks["all_passed"] = all(checks.values())

    report = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "baseline": baseline,
        "s7_dependency_failure": {"run": s7_fail, "state": s7_state},
        "s1_cold_startup": {"run": s1, "state": s1_state, "health": s1_health},
        "s3_repeated_startup": {"run": s3, "state": s3_state, "health": s3_health},
        "s2_warm_startup": {"run": s2, "state": s2_state, "health": s2_health},
        "s4_shutdown": {"run": s4, "state": s4_state},
        "s5_repeated_shutdown": {"run": s5, "state": s5_state},
        "checks": checks,
    }
    OUT_EVIDENCE.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"checks": checks, "elapsed_s": {k: v["run"]["elapsed_s"] for k, v in report.items() if isinstance(v, dict) and "run" in v}}, indent=2))
    return 0 if checks["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
