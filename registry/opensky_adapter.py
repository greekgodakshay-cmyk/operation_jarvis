"""
JARVIS Capability Adapter for OpenSky Desktop Interaction Engine.
Exposes supervised status, launch, and stop capabilities via CapabilityRegistry.
"""
import os
import subprocess
from typing import Any, Dict

from core.opensky_bridge import (
    OPENSKY_EXE,
    OPENSKY_USER_DATA,
    get_or_create_bridge_token,
    opensky_bridge,
)
from security.policy_engine import policy_engine


def tool_opensky_status() -> Dict[str, Any]:
    """Inspects OpenSky installation, running state, Whisper adapter, and VRAM lifecycle status."""
    return opensky_bridge.get_status()


def tool_opensky_stop() -> Dict[str, Any]:
    """Cancels active OpenSky bridge tasks and sends --stop to any running OpenSky instance."""
    opensky_bridge.cancel_active()
    if OPENSKY_EXE.exists():
        try:
            subprocess.Popen(
                [str(OPENSKY_EXE), f"--user-data-dir={OPENSKY_USER_DATA}", "--stop"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
    return {"ok": True, "message": "OpenSky stop signal sent."}


def tool_opensky_launch() -> Dict[str, Any]:
    """
    Launches OpenSky in isolated user-data-dir configured strictly for JARVIS CustomGateway.
    Gated as LEVEL_3_RESTRICTED in JARVIS CapabilityRegistry.
    """
    if policy_engine.is_emergency_stopped():
        return {"ok": False, "error": "EMERGENCY STOP ACTIVE."}
    if not OPENSKY_EXE.exists():
        return {"ok": False, "error": f"OpenSky executable missing at {OPENSKY_EXE}"}

    env = os.environ.copy()
    env["OPENSKY_CUSTOM_BASE_URL"] = "http://127.0.0.1:8000/api/v1/opensky/v1"
    env["OPENSKY_CUSTOM_API_KEY"] = get_or_create_bridge_token()

    proc = subprocess.Popen(
        [str(OPENSKY_EXE), f"--user-data-dir={OPENSKY_USER_DATA}"],
        env=env,
        cwd=str(OPENSKY_EXE.parent),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return {"ok": True, "pid": proc.pid, "user_data_dir": str(OPENSKY_USER_DATA)}


def tool_desktop_list_apps(filter_query: str = "", limit: int = 50) -> Dict[str, Any]:
    """Lists verified registered Windows applications discovered from Start Menu, App Paths, and StartApps."""
    from core.app_registry import app_registry
    apps = app_registry.list_applications(filter_query=filter_query, limit=limit)
    return {"ok": True, "count": len(apps), "apps": apps}


def tool_desktop_active_window() -> Dict[str, Any]:
    """Returns the currently active Windows foreground application and window title."""
    from core.app_registry import app_registry
    return app_registry.get_active_window()


def tool_desktop_open_app(app_name: str) -> Dict[str, Any]:
    """Launches a verified registered Windows application and confirms process/window startup."""
    from core.app_registry import app_registry
    return app_registry.open_application(app_name)


def tool_desktop_close_app(app_name: str = "") -> Dict[str, Any]:
    """Gracefully closes a named registered app or the most recently opened app."""
    from core.app_registry import app_registry
    if not (app_name or "").strip():
        return app_registry.close_last_opened()
    return app_registry.close_application(app_name)


def tool_desktop_observe(question: str = "What application and content are currently visible on the desktop?", allow_screenshot: bool = True) -> Dict[str, Any]:
    """Observes the active Windows desktop using authorized screen capture and local Qwen 3.5 9B vision."""
    from core.desktop_observer import observe_desktop
    return observe_desktop(question=question, allow_screenshot=allow_screenshot)
