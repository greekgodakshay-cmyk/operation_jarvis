"""Run live Bonsai 8192 context & cancellation pytest suite under GpuLock."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.bonsai_client import bonsai_client
from core.model_lifecycle import ModelLifecycleController
from tools.alpha_omega.gpu_guard import GpuLock, check_launch_headroom


def main() -> int:
    ctrl = ModelLifecycleController(min_switch_interval_sec=0.0)
    with GpuLock(label="bonsai_live_suite"):
        check_launch_headroom(min_ram_gib=9.5, planned_gpu_mib=5300, headroom_mib=400)
        try:
            sw = ctrl.switch_to_bonsai(timeout_sec=45.0, force=True)
            assert sw["ok"], sw
            res = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_bonsai_context_and_cancellation.py"],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=360,
            )
            print("PYTEST_RC:", res.returncode)
            print(res.stdout)
            if res.stderr:
                print("STDERR:", res.stderr)

            # Verify reasoning-enabled mode (think=True) preserves final answer cleanly
            r_think = bonsai_client.chat(
                [{"role": "user", "content": "What is 14 + 28? Reply concisely with the number."}],
                max_tokens=512,
                temperature=0.0,
                think=True,
            )
            print(json.dumps({
                "think_on_content": r_think.get("content", "")[:120],
                "think_on_reasoning_len": len(r_think.get("thinking") or ""),
            }))
            return int(res.returncode)
        finally:
            ctrl.stop_bonsai()


if __name__ == "__main__":
    raise SystemExit(main())
