"""
FastAPI Router for JARVIS One-Tap Voice Session Controller & Verified Windows App Registry.
Strictly restricted to loopback clients (127.0.0.1 / ::1) with proxy-header rejection.
"""
import re
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from core.app_registry import app_registry
from core.opensky_bridge import verify_loopback_request
from core.voice_profiles import AUDIO_CACHE_DIR
from core.voice_session import voice_session

voice_router = APIRouter(tags=["jarvis-voice-session"])

SAFE_AUDIO_NAME = re.compile(r"^voice_[a-f0-9]+\.wav$")


def _assert_loopback(request: Request) -> None:
    host = request.client.host if request.client else None
    ok, reason = verify_loopback_request(host, dict(request.headers))
    if not ok:
        raise HTTPException(status_code=403, detail=reason)


@voice_router.get("/api/v1/voice/session/status")
def voice_session_status(request: Request):
    _assert_loopback(request)
    status = voice_session.get_status()
    status["devices"] = voice_session.get_audio_devices()
    return status


class SessionStartRequest(BaseModel):
    mode: str = "browser"


@voice_router.post("/api/v1/voice/session/start")
def voice_session_start(request: Request, req: Optional[SessionStartRequest] = None):
    _assert_loopback(request)
    mode = req.mode if req else "browser"
    return voice_session.start_session(mode=mode)


@voice_router.post("/api/v1/voice/session/stop")
def voice_session_stop(request: Request):
    _assert_loopback(request)
    return voice_session.stop_session("Operator stop request")


@voice_router.post("/api/v1/voice/session/toggle")
def voice_session_toggle(request: Request, req: Optional[SessionStartRequest] = None):
    _assert_loopback(request)
    mode = req.mode if req else "browser"
    return voice_session.toggle_session(mode=mode)


@voice_router.post("/api/v1/voice/session/turn")
async def voice_session_turn(
    request: Request,
    file: UploadFile = File(...),
    language: str = Form(default="en"),
    play_on_host: bool = Form(default=False),
):
    _assert_loopback(request)
    wav_bytes = await file.read()
    if not wav_bytes or len(wav_bytes) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Invalid or oversized audio payload.")
    return voice_session.process_audio_turn(
        wav_bytes=wav_bytes,
        language=language,
        play_on_host=play_on_host,
        synthesize_audio=True,
    )


@voice_router.post("/api/v1/voice/session/playback_done")
def voice_session_playback_done(request: Request):
    _assert_loopback(request)
    return voice_session.notify_playback_finished()


@voice_router.get("/api/v1/voice/session/audio/{filename}")
def voice_session_audio(filename: str, request: Request):
    _assert_loopback(request)
    if not SAFE_AUDIO_NAME.match(filename):
        raise HTTPException(status_code=400, detail="Invalid audio filename.")
    target = (AUDIO_CACHE_DIR / filename).resolve()
    if not str(target).startswith(str(AUDIO_CACHE_DIR.resolve())) or not target.is_file():
        raise HTTPException(status_code=404, detail="Audio clip not found.")
    return FileResponse(str(target), media_type="audio/wav")


@voice_router.get("/api/v1/desktop/apps")
def desktop_list_apps(request: Request, filter_query: str = "", limit: int = 100):
    _assert_loopback(request)
    apps = app_registry.list_applications(filter_query=filter_query, limit=limit)
    return {"ok": True, "count": len(apps), "apps": apps}


@voice_router.get("/api/v1/desktop/active")
def desktop_active_window(request: Request):
    _assert_loopback(request)
    return app_registry.get_active_window()


class OpenAppRequest(BaseModel):
    app_name: str


@voice_router.post("/api/v1/desktop/apps/open")
def desktop_open_app(req: OpenAppRequest, request: Request):
    _assert_loopback(request)
    return app_registry.open_application(req.app_name)


@voice_router.get("/api/v1/desktop/apps/state")
def desktop_app_state(app_name: str, request: Request):
    _assert_loopback(request)
    return app_registry.get_app_state(app_name)


# --- Explicit Voice Dictation Endpoints (Loopback Only) ---

class DictationStartRequest(BaseModel):
    target_app: str = "notepad"


@voice_router.get("/api/v1/voice/dictation/status")
def voice_dictation_status(request: Request):
    _assert_loopback(request)
    st = voice_session.get_status()
    return {
        "ok": True,
        "state": st.get("state"),
        "dictation_active": st.get("dictation_active"),
        "dictation_paused": st.get("dictation_paused"),
        "target_app": st.get("dictation_target_app"),
        "target_hwnd": st.get("dictation_target_hwnd"),
        "insert_count": st.get("dictation_insert_count"),
        "duplicate_suppressed": st.get("dictation_duplicate_suppressed"),
        "last_metrics": st.get("dictation_last_metrics"),
        "whisper_ready": st.get("whisper_ready"),
    }


@voice_router.post("/api/v1/voice/dictation/start")
def voice_dictation_start(request: Request, req: Optional[DictationStartRequest] = None):
    _assert_loopback(request)
    return voice_session.start_dictation(target_app=req.target_app if req else "notepad")


@voice_router.post("/api/v1/voice/dictation/pause")
def voice_dictation_pause(request: Request):
    _assert_loopback(request)
    return voice_session.pause_dictation()


@voice_router.post("/api/v1/voice/dictation/resume")
def voice_dictation_resume(request: Request):
    _assert_loopback(request)
    return voice_session.resume_dictation()


@voice_router.post("/api/v1/voice/dictation/stop")
def voice_dictation_stop(request: Request):
    _assert_loopback(request)
    return voice_session.stop_dictation()


@voice_router.post("/api/v1/voice/dictation/turn")
async def voice_dictation_turn(
    request: Request,
    file: UploadFile = File(...),
    language: str = Form(default="en"),
    insert_into_target: bool = Form(default=True),
):
    _assert_loopback(request)
    wav_bytes = await file.read()
    if not wav_bytes or len(wav_bytes) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Invalid or oversized audio payload.")
    return voice_session.dictate_wav_bytes(
        wav_bytes=wav_bytes,
        language=language,
        insert_into_target=insert_into_target,
    )


class IntentExecuteRequest(BaseModel):
    message: str
    allow_desktop_observation: bool = True
    model_override: Optional[str] = None


@voice_router.post("/api/v1/intent")
def execute_unified_intent(req: IntentExecuteRequest, request: Request):
    """Canonical unified execution pipeline: Understand -> Plan -> Authorize -> Execute -> Observe -> Verify -> Respond."""
    _assert_loopback(request)
    from core.intent_router import intent_router
    return intent_router.route_and_execute(
        req.message,
        allow_desktop_observation=req.allow_desktop_observation,
        model_override=req.model_override,
    )
