from unittest.mock import Mock

import pytest

from core.model_lifecycle import ModelLifecycleController


@pytest.fixture
def controller(monkeypatch):
    model = ModelLifecycleController()
    for name in ("stop_bonsai", "unload_qwen_models", "_save_state", "verify_vram_released"):
        monkeypatch.setattr(model, name, Mock(return_value=False))
    monkeypatch.setattr(model, "check_bonsai_status", lambda: {"running": False, "healthy": False})
    return model


def test_resident_qwen_avoids_teardown(controller, monkeypatch):
    monkeypatch.setattr(controller, "check_ollama_status", lambda: {"running": True, "loaded_models": ["qwen3.5:9b"]})
    assert controller.switch_to_qwen()["ok"]
    controller.stop_bonsai.assert_not_called()
    controller.verify_vram_released.assert_not_called()


def test_low_headroom_prevents_launch(controller):
    controller.unload_qwen_models.return_value = True
    assert not controller.switch_to_bonsai()["ok"]
    controller.verify_vram_released.assert_called_once()
    controller._save_state.assert_not_called()


@pytest.mark.parametrize("resident,expected,stops", [
    ([], True, []), (["qwen3.5:9b"], True, ["qwen3.5:9b"]),
    (["unmanaged", "qwen3.5:9b"], False, []),
])
def test_selective_unload(monkeypatch, resident, expected, stops):
    import httpx
    real = httpx.Client
    calls = []

    def serve(request):
        import json
        if request.method == "GET":
            return httpx.Response(200, json={"models": [{"name": n} for n in resident]})
        body = json.loads(request.content)
        assert body["keep_alive"] == 0
        calls.append(body["model"])
        return httpx.Response(200, json={})

    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(serve), **kw))
    assert ModelLifecycleController().unload_qwen_models() is expected
    assert calls == stops


def test_loading_bonsai_prevents_duplicate_start(controller, monkeypatch):
    monkeypatch.setattr(controller, "check_bonsai_status", lambda: {"running": True, "healthy": False})
    assert not controller.switch_to_bonsai()["ok"]
    controller.unload_qwen_models.assert_not_called()


def test_ollama_timeout_does_not_record_ready(controller, monkeypatch):
    monkeypatch.setattr(controller, "check_ollama_status", lambda: {"running": False})
    controller.stop_bonsai.return_value = True
    controller.verify_vram_released.return_value = True
    monkeypatch.setattr("core.model_lifecycle.subprocess.run", Mock())
    assert not controller.switch_to_qwen(timeout_sec=0)["ok"]
    controller._save_state.assert_not_called()


def test_failed_bonsai_shutdown_blocks_qwen(controller, monkeypatch):
    monkeypatch.setattr(controller, "check_ollama_status", lambda: {"running": True, "loaded_models": []})
    monkeypatch.setattr(controller, "check_bonsai_status", lambda: {"running": True, "healthy": True})
    controller.stop_bonsai.return_value = False
    assert not controller.switch_to_qwen()["ok"]
    controller.verify_vram_released.assert_not_called()
    controller._save_state.assert_not_called()


def test_shutdown_command_failure_is_not_success(monkeypatch):
    model = ModelLifecycleController()
    monkeypatch.setattr("core.model_lifecycle.subprocess.run", Mock(return_value=Mock(returncode=1)))
    assert model.stop_bonsai() is False
