"""Live GPU-locked verification of Qwen <-> Bonsai lifecycle transitions and optimized configs."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.bonsai_client import bonsai_client
from core.llm_client import llm_client
from core.model_lifecycle import ModelLifecycleController
from tools.alpha_omega.gpu_guard import GpuLock, check_launch_headroom


def _stop_owned_ollama() -> None:
    cmd = (
        "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | "
        "Where-Object { $_.Name -match 'ollama' -and $_.CommandLine -match '\\bserve\\b' } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, timeout=10)


def main() -> int:
    ctrl = ModelLifecycleController(min_switch_interval_sec=0.0)
    with GpuLock(label="live_switch_verify"):
        check_launch_headroom(min_ram_gib=4.0, planned_gpu_mib=500, headroom_mib=500)
        try:
            # 1. Start/switch to Qwen and run optimized inference
            t0 = time.monotonic()
            sw_q1 = ctrl.switch_to_qwen(timeout_sec=30.0, force=True)
            assert sw_q1["ok"], sw_q1
            res_q = llm_client.chat(
                [{"role": "user", "content": "Return only the number equal to six times seven."}],
                num_predict=16,
                temperature=0.0,
                think=False,
                seed=42,
            )
            q_content = res_q["content"].strip()
            assert "42" in q_content, res_q
            st_q = ctrl.get_status()
            print(json.dumps({
                "step": "qwen_active",
                "switch_s": round(time.monotonic() - t0, 3),
                "reply": q_content,
                "duration_s": res_q.get("duration_seconds"),
                "vram_mib": st_q["gpu"].get("memory_used_mib"),
                "state": st_q["lifecycle_state"],
            }), flush=True)

            # 2. Switch Qwen -> Bonsai (unloads Qwen, verifies VRAM & RAM, launches Bonsai -ngl 46 -c 8192 q8_0 KV)
            t1 = time.monotonic()
            sw_b = ctrl.switch_to_bonsai(timeout_sec=45.0, force=True)
            assert sw_b["ok"], sw_b
            ctx_sz = bonsai_client.get_context_size()
            assert ctx_sz == 8192, f"Expected 8192, got {ctx_sz}"
            res_b = bonsai_client.chat(
                [{"role": "user", "content": "Return only the number equal to six times seven."}],
                max_tokens=32,
                temperature=0.0,
                stream=False,
                think=False,
            )
            assert "42" in res_b.get("content", ""), res_b
            st_b = ctrl.get_status()
            print(json.dumps({
                "step": "bonsai_active",
                "switch_s": round(time.monotonic() - t1, 3),
                "ctx_size": ctx_sz,
                "reply": res_b.get("content", "").strip()[:80],
                "duration_s": res_b.get("duration_seconds"),
                "vram_mib": st_b["gpu"].get("memory_used_mib"),
                "state": st_b["lifecycle_state"],
            }), flush=True)

            # 3. Switch Bonsai -> Qwen
            t2 = time.monotonic()
            sw_q2 = ctrl.switch_to_qwen(timeout_sec=30.0, force=True)
            assert sw_q2["ok"], sw_q2
            assert not ctrl.check_bonsai_status()["running"]
            res_q2 = llm_client.chat(
                [{"role": "user", "content": "Return only 42."}],
                num_predict=16,
                temperature=0.0,
                think=False,
                seed=42,
            )
            assert "42" in res_q2["content"], res_q2
            print(json.dumps({
                "step": "qwen_restored",
                "switch_s": round(time.monotonic() - t2, 3),
                "reply": res_q2["content"].strip(),
                "duration_s": res_q2.get("duration_seconds"),
                "vram_mib": ctrl.get_gpu_telemetry().get("memory_used_mib"),
            }), flush=True)
        finally:
            if ctrl.check_bonsai_status()["running"]:
                ctrl.stop_bonsai()
            ctrl.unload_qwen_models()
            _stop_owned_ollama()
    print("LIVE_SWITCH_VERIFY_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
