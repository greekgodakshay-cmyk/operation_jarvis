"""
FastAPI Router for JARVIS <-> OpenSky Localhost Bridge.
Strictly restricted to loopback clients (127.0.0.1 / ::1) with Bearer auth
and proxy-header rejection so Tailscale / external networks cannot reach it.
"""
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

from core.opensky_bridge import (
    OPENSKY_EXE,
    OPENSKY_USER_DATA,
    BridgeSecurityError,
    BridgeValidationError,
    get_or_create_bridge_token,
    opensky_bridge,
    verify_bearer_token,
    verify_loopback_request,
)
from security.policy_engine import policy_engine
from storage.audit_logger import audit_logger

opensky_router = APIRouter(prefix="/api/v1/opensky", tags=["opensky-bridge"])

WHISPER_SCRIPT = Path(r"C:\Users\Akshay aravind .rv\operation_jarvis\scripts\whisper_server.py")
VOICE_PYTHON = Path(r"C:\Users\Akshay aravind .rv\LOCAL_AI_MEMORY\.venv_voice\Scripts\python.exe")


def _assert_loopback(request: Request) -> None:
    client_host = request.client.host if request.client else None
    ok, reason = verify_loopback_request(client_host, dict(request.headers))
    if not ok:
        audit_logger.log_event(
            task_id="opensky_bridge",
            event_type="opensky_network_violation",
            details={"client": client_host, "reason": reason},
        )
        raise HTTPException(status_code=403, detail=reason)


def _assert_authorized(request: Request, authorization: Optional[str]) -> None:
    _assert_loopback(request)
    if not verify_bearer_token(authorization):
        raise HTTPException(status_code=401, detail="Invalid or missing bridge Bearer token.")


@opensky_router.get("/health")
def opensky_health(request: Request):
    _assert_loopback(request)
    return opensky_bridge.get_status()


@opensky_router.get("/v1/models")
def opensky_list_models(request: Request, authorization: Optional[str] = Header(default=None)):
    _assert_authorized(request, authorization)
    return {
        "object": "list",
        "data": [
            {"id": "jarvis-qwen3.5:9b", "object": "model", "owned_by": "operation-jarvis"},
            {"id": "jarvis-bonsai-2-27b", "object": "model", "owned_by": "operation-jarvis"},
        ],
    }


@opensky_router.post("/v1/chat/completions")
async def opensky_chat_completions(
    request: Request,
    authorization: Optional[str] = Header(default=None),
):
    _assert_authorized(request, authorization)
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON request body.")

    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Request body must be a JSON object.")

    try:
        return opensky_bridge.handle_chat_completions(body)
    except BridgeSecurityError as se:
        audit_logger.log_event(
            task_id="opensky_bridge",
            event_type="opensky_policy_blocked",
            details={"reason": str(se)},
        )
        raise HTTPException(status_code=403, detail=str(se))
    except BridgeValidationError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as exc:
        logger_msg = str(exc)
        audit_logger.log_event(
            task_id="opensky_bridge",
            event_type="opensky_bridge_error",
            details={"error": logger_msg[:300]},
        )
        raise HTTPException(status_code=502, detail=f"Local model execution failed: {logger_msg}")


class BridgeConfigUpdate(BaseModel):
    speak_final_replies: Optional[bool] = None
    use_memory_context: Optional[bool] = None
    default_model: Optional[str] = None


@opensky_router.post("/config")
def opensky_update_config(
    cfg: BridgeConfigUpdate,
    request: Request,
    authorization: Optional[str] = Header(default=None),
):
    _assert_authorized(request, authorization)
    updates: Dict[str, Any] = {}
    if cfg.speak_final_replies is not None:
        updates["speak_final_replies"] = cfg.speak_final_replies
    if cfg.use_memory_context is not None:
        updates["use_memory_context"] = cfg.use_memory_context
    if cfg.default_model is not None:
        if cfg.default_model not in ("jarvis-qwen3.5:9b", "jarvis-bonsai-2-27b"):
            raise HTTPException(status_code=400, detail="Unsupported default_model.")
        updates["default_model"] = cfg.default_model
    return {"ok": True, "config": opensky_bridge.save_config(updates)}


@opensky_router.post("/stop")
def opensky_stop_session(request: Request):
    """Immediately cancels active OpenSky bridge work and stops any live OpenSky session."""
    _assert_loopback(request)
    opensky_bridge.cancel_active()
    if OPENSKY_EXE.exists():
        try:
            subprocess.Popen(
                [str(OPENSKY_EXE), f"--user-data-dir={OPENSKY_USER_DATA}", "--stop"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass
    audit_logger.log_event(
        task_id="opensky_bridge",
        event_type="opensky_stopped",
        details={"source": "api_stop"},
    )
    return {"ok": True, "message": "OpenSky stop signal dispatched."}


@opensky_router.post("/emergency_stop")
def opensky_emergency_stop(request: Request):
    """Triggers global JARVIS emergency stop and halts OpenSky immediately."""
    _assert_loopback(request)
    opensky_bridge.cancel_active()
    res = policy_engine.trigger_emergency_stop()
    if OPENSKY_EXE.exists():
        try:
            subprocess.Popen(
                [str(OPENSKY_EXE), f"--user-data-dir={OPENSKY_USER_DATA}", "--stop"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass
    return {"ok": True, "policy": res, "opensky_stopped": True}


@opensky_router.post("/launch")
def opensky_launch(
    request: Request,
    authorization: Optional[str] = Header(default=None),
):
    """Launches OpenSky in isolated user-data-dir bound strictly to JARVIS CustomGateway."""
    _assert_authorized(request, authorization)
    if policy_engine.is_emergency_stopped():
        raise HTTPException(status_code=403, detail="EMERGENCY STOP ACTIVE.")
    if not OPENSKY_EXE.exists():
        raise HTTPException(status_code=404, detail="OpenSky executable not found.")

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
    audit_logger.log_event(
        task_id="opensky_bridge",
        event_type="opensky_launched",
        details={"pid": proc.pid},
    )
    return {"ok": True, "pid": proc.pid, "user_data_dir": str(OPENSKY_USER_DATA)}
