"""Tests for Alpha Omega Qwen adaptive context, progressive tools, and Resource Governor."""
import sys
import threading
import time
from pathlib import Path
from unittest.mock import Mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.llm_client import _select_safe_ollama_num_gpu, select_adaptive_num_ctx
from core.model_lifecycle import LifecycleState, ModelLifecycleController
from registry.capability_registry import capability_registry


def test_adaptive_num_ctx_tiers_and_gpu_fallback(monkeypatch):
    short = [{"role": "user", "content": "What is 6 * 7?"}]
    assert select_adaptive_num_ctx(short, num_predict=128) == 2048

    with_image = [{"role": "user", "content": "Describe screen", "images": ["abc", "def"]}]
    assert select_adaptive_num_ctx(with_image, num_predict=512) == 4096

    medium = [{"role": "user", "content": "word " * 1800}]
    assert select_adaptive_num_ctx(medium, num_predict=512) == 4096

    large = [{"role": "user", "content": "word " * 4500}]
    assert select_adaptive_num_ctx(large, num_predict=1024) == 8192

    # Resource-aware num_gpu fallback when VRAM headroom is constrained
    monkeypatch.setattr(
        "core.model_lifecycle.model_lifecycle.get_gpu_telemetry_cached",
        lambda max_age_sec=2.0: {"available": True, "memory_total_mib": 6141, "memory_used_mib": 2500},
    )
    monkeypatch.setattr(
        "core.model_lifecycle.model_lifecycle.check_ollama_status",
        lambda: {"running": True, "loaded_models": []},
    )
    assert _select_safe_ollama_num_gpu() is None

    monkeypatch.setattr(
        "core.model_lifecycle.model_lifecycle.get_gpu_telemetry_cached",
        lambda max_age_sec=2.0: {"available": True, "memory_total_mib": 6141, "memory_used_mib": 200},
    )
    assert _select_safe_ollama_num_gpu() == 99


def test_progressive_tool_disclosure_bounded_and_relevant():
    tools = capability_registry.find_relevant_tools("Check git status and read file README.md", limit=10)
    assert 1 <= len(tools) <= 10
    names = {t["function"]["name"] for t in tools}
    assert "git_status" in names or "read_file" in names


def test_lifecycle_states_serialization_and_cooldown(monkeypatch, tmp_path):
    state_file = tmp_path / "active_model.json"
    monkeypatch.setattr("core.model_lifecycle.STATE_FILE", state_file)
    ctrl = ModelLifecycleController(min_switch_interval_sec=5.0)

    # All 9 required logical states exist
    expected = {
        "OFFLINE", "STARTING", "LOADING", "READY", "BUSY",
        "DRAINING", "STOPPING", "FAILED", "RECOVERING",
    }
    assert {s.value for s in LifecycleState} == expected

    # Track request transitions READY -> BUSY -> READY
    ctrl._set_state(LifecycleState.READY)
    with ctrl.track_request():
        assert ctrl._state == LifecycleState.BUSY
        assert ctrl.drain_requests(timeout_sec=0.1) is False
    assert ctrl._state == LifecycleState.READY
    assert ctrl.drain_requests(timeout_sec=0.1) is True

    # Concurrent switch serialization: second concurrent caller gets busy rejection
    entered = threading.Event()
    release = threading.Event()

    def slow_unload():
        entered.set()
        release.wait(timeout=2.0)
        return True

    monkeypatch.setattr(ctrl, "check_bonsai_status", lambda: {"running": False, "healthy": False})
    monkeypatch.setattr(ctrl, "unload_qwen_models", slow_unload)
    monkeypatch.setattr(ctrl, "verify_vram_released", lambda target_mib=1800: False)

    out1 = {}
    t1 = threading.Thread(target=lambda: out1.update(ctrl.switch_to_bonsai()))
    t1.start()
    assert entered.wait(timeout=1.5)
    out2 = ctrl.switch_to_bonsai()
    assert out2["ok"] is False and out2["active"] == "busy"
    release.set()
    t1.join(timeout=2.0)

    # Interrupted switch recovery
    ctrl._save_transition_marker("bonsai", "starting_bonsai")
    rec = ctrl.recover_interrupted_switch()
    assert rec["ok"] is True and rec["recovered"] is True
    assert ctrl.get_status()["interrupted_transition"] is None

    # Anti-thrash cooldown blocks rapid back-to-back switches when not forced
    ctrl._last_switch_at = time.monotonic()
    monkeypatch.setattr(ctrl, "check_ollama_status", lambda: {"running": True, "loaded_models": []})
    monkeypatch.setattr(ctrl, "check_bonsai_status", lambda: {"running": True, "healthy": True})
    cd_res = ctrl.switch_to_qwen(force=False)
    assert cd_res["ok"] is False and cd_res["active"] == "cooldown"


def test_bonsai_ram_headroom_guard(monkeypatch, tmp_path):
    monkeypatch.setattr("core.model_lifecycle.STATE_FILE", tmp_path / "active_model.json")
    ctrl = ModelLifecycleController(min_switch_interval_sec=0.0)
    monkeypatch.setattr(ctrl, "check_bonsai_status", lambda: {"running": False, "healthy": False})
    monkeypatch.setattr(ctrl, "unload_qwen_models", lambda: True)
    monkeypatch.setattr(ctrl, "verify_vram_released", lambda target_mib=1800: True)
    monkeypatch.setattr(
        ctrl,
        "get_gpu_telemetry",
        lambda: {"available": True, "memory_total_mib": 6141, "memory_used_mib": 100},
    )
    # 6.0 GiB pre-launch RAM would pass naive 4.0 GiB check, but projected remaining is negative (-2.5 GiB)
    monkeypatch.setattr(
        ctrl,
        "get_host_memory",
        lambda: {"ram_total_gib": 24.0, "ram_available_gib": 6.0, "commit_free_gib": 14.0},
    )
    res = ctrl.switch_to_bonsai()
    assert res["ok"] is False and "Projected remaining RAM" in res["error"]

    # At 10.1 GiB RAM, bonsai_8192 (8.8 GiB) projects 1.3 < 1.5 GiB, while bonsai_4096 (8.5 GiB) projects 1.6 >= 1.5 GiB
    monkeypatch.setattr(
        ctrl,
        "get_host_memory",
        lambda: {"ram_total_gib": 24.0, "ram_available_gib": 10.1, "commit_free_gib": 14.0},
    )
    assert ctrl.evaluate_admission("bonsai_8192")["admitted"] is False
    assert ctrl.evaluate_admission("bonsai_4096")["admitted"] is True
