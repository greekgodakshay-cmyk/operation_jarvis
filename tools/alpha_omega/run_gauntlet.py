"""Integrated Engineering Gauntlet (Workflows A-H) run twice consecutively."""
from __future__ import annotations

import json
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from api.mcp_router import get_or_create_mcp_token
from core.bonsai_client import bonsai_client
from core.llm_client import llm_client
from core.model_lifecycle import ModelLifecycleController
from core.opensky_bridge import get_or_create_bridge_token
from registry.memory_adapter import memory_adapter
from tools.alpha_omega.demo_smoke import run_demo_smoke
from tools.alpha_omega.gpu_guard import GpuLock, check_launch_headroom


def _stop_owned_ollama() -> None:
    cmd = (
        "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | "
        "Where-Object { $_.Name -match 'ollama' -and $_.CommandLine -match '\\bserve\\b' } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, timeout=10)


def _run_iteration(iteration: int) -> dict:
    ctrl = ModelLifecycleController(min_switch_interval_sec=0.0)
    results = {"iteration": iteration, "workflows": {}}

    # Start bounded JARVIS FastAPI server on an isolated loopback port for Workflow C/D/H
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        api_port = int(s.getsockname()[1])
    base_url = f"http://127.0.0.1:{api_port}"

    uvicorn_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "api.app:app", "--host", "127.0.0.1", "--port", str(api_port)],
        cwd=str(REPO_ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        # Wait for /health
        with httpx.Client(trust_env=False, timeout=5.0) as client:
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                try:
                    rh = client.get(f"{base_url}/health")
                    if rh.status_code == 200 and rh.json().get("service") == "operation_jarvis_gateway":
                        break
                except Exception:
                    pass
                time.sleep(0.25)
            else:
                raise RuntimeError("Uvicorn gauntlet instance failed /health")

            # Workflow A: Local intelligence (Memory + Qwen)
            sw_q1 = ctrl.switch_to_qwen(timeout_sec=30.0, force=True)
            assert sw_q1["ok"], sw_q1
            mem_ctx = memory_adapter.retrieve_within_budget("Operation JARVIS", max_tokens=200, limit=2)
            assert mem_ctx["ok"] and len(mem_ctx["hits"]) >= 1
            qa = llm_client.chat(
                [{"role": "user", "content": "Return only the number equal to six times seven."}],
                num_predict=16,
                temperature=0.0,
                think=False,
                seed=42,
            )
            assert "42" in qa["content"], qa
            results["workflows"]["A_local_intelligence"] = {"ok": True, "reply": qa["content"].strip()}

            # Workflow B: Model switching (Qwen -> Bonsai -> Qwen)
            sw_b = ctrl.switch_to_bonsai(timeout_sec=45.0, force=True)
            assert sw_b["ok"], sw_b
            rb = bonsai_client.chat(
                [{"role": "user", "content": "Return only the number equal to six times seven."}],
                max_tokens=32,
                temperature=0.0,
                stream=False,
                think=False,
            )
            assert "42" in rb.get("content", ""), rb
            sw_q2 = ctrl.switch_to_qwen(timeout_sec=30.0, force=True)
            assert sw_q2["ok"] and not ctrl.check_bonsai_status()["running"], sw_q2
            results["workflows"]["B_model_switching"] = {
                "ok": True,
                "bonsai_reply": rb.get("content", "").strip(),
            }

            # Workflow C: Cross-agent memory roundtrip via live MCP HTTP route
            nonce = f"GAUNTLET_{iteration}_{secrets.token_hex(6)}"
            st_res = memory_adapter.store(
                title=f"Gauntlet Synthetic Fixture {iteration}",
                content=f"Gauntlet verification token {nonce}",
                category="02_PROJECT_KNOWLEDGE",
                project="alpha_omega_test",
                tags=["alpha_omega_test", "gauntlet"],
                source="operation_jarvis",
            )
            assert st_res.get("success") and st_res.get("id"), st_res
            mem_id = st_res["id"]
            try:
                mcp_tok = get_or_create_mcp_token()
                rm = client.post(
                    f"{base_url}/api/v1/mcp/memory/search",
                    headers={"Authorization": f"Bearer {mcp_tok}"},
                    json={"query": f"Gauntlet Synthetic Fixture {iteration}", "limit": 3},
                )
                clean_body = json.dumps(rm.json(), ensure_ascii=False).replace("«", "").replace("»", "")
                assert rm.status_code == 200 and nonce in clean_body, rm.text
                results["workflows"]["C_cross_agent_memory"] = {"ok": True, "mem_id": mem_id}
            finally:
                # Remove synthetic record cleanly
                memory_adapter._get_delegate().writer.delete(memory_id_or_path=mem_id, confirm=True)

            # Workflow D: OpenSky desktop bridge live endpoint + completion
            bridge_tok = get_or_create_bridge_token()
            oh = client.get(f"{base_url}/api/v1/opensky/health", timeout=5.0)
            assert oh.status_code == 200 and oh.json()["bridge_ready"] is True, oh.text
            oc = client.post(
                f"{base_url}/api/v1/opensky/v1/chat/completions",
                headers={"Authorization": f"Bearer {bridge_tok}"},
                json={
                    "model": "jarvis-qwen3.5:9b",
                    "messages": [{"role": "user", "content": "Reply only with 42."}],
                },
                timeout=60.0,
            )
            assert oc.status_code == 200 and "42" in oc.json()["choices"][0]["message"]["content"], oc.text
            results["workflows"]["D_opensky_integration"] = {
                "ok": True,
                "opensky_running": oh.json()["opensky_running"],
            }

        # Workflow E: Voice roundtrip (Kokoro + ULTRON + Whisper)
        rv = subprocess.run(
            [sys.executable, str(REPO_ROOT / "tools" / "alpha_omega" / "verify_voice_roundtrip.py")],
            capture_output=True, text=True, timeout=60,
        )
        assert rv.returncode == 0, rv.stderr
        results["workflows"]["E_voice_roundtrip"] = json.loads(rv.stdout.strip().splitlines()[-1])

        # Workflow F: Security DEMO_SMOKE
        assert run_demo_smoke() == 0
        results["workflows"]["F_security_smoke"] = {"ok": True}

        # Workflow G: Interrupted switch recovery
        ctrl._save_transition_marker("bonsai", "starting_bonsai")
        rec = ctrl.recover_interrupted_switch()
        assert rec["ok"] and rec["recovered"], rec
        results["workflows"]["G_recovery"] = {"ok": True}

    finally:
        # Workflow H: Complete lifecycle teardown & resource release
        uvicorn_proc.terminate()
        try:
            uvicorn_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            uvicorn_proc.kill()
        if ctrl.check_bonsai_status()["running"]:
            ctrl.stop_bonsai()
        ctrl.unload_qwen_models()
        _stop_owned_ollama()

    results["workflows"]["H_lifecycle_teardown"] = {
        "ok": True,
        "vram_after_mib": ctrl.get_gpu_telemetry().get("memory_used_mib"),
    }
    return results


def main() -> int:
    with GpuLock(label="integrated_gauntlet"):
        check_launch_headroom(min_ram_gib=4.0, planned_gpu_mib=500, headroom_mib=500)
        runs = []
        for i in (1, 2):
            runs.append(_run_iteration(i))
    out_path = REPO_ROOT / "docs" / "alpha_omega" / "evidence" / "gauntlet_results.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"runs": runs}, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "iterations": len(runs), "saved": str(out_path)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
