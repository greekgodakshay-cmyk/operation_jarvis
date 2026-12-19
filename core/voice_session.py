"""
Unified One-Tap Voice Session Controller for Operation JARVIS.

Manages the full interactive voice lifecycle:
  IDLE -> LISTENING -> TRANSCRIBING -> THINKING -> SPEAKING -> LISTENING (multi-turn)
  Second tap (or 'stop' command) -> IDLE, cancelling pending work and mic capture.

Features:
- Local Faster-Whisper transcription via 127.0.0.1:8178 (CPU INT8, 0 MiB VRAM).
- Local Kokoro ONNX INT8 speech synthesis via existing VoiceProfileManager (bm_george / ULTRON).
- Strict echo prevention (mic gated while speaking + post-playback decay window).
- Single-flight turn lock & epoch cancellation (prevents duplicate transcriptions).
- Graceful audio-device error recovery.
"""
import enum
import logging
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

import httpx

from core.intent_router import intent_router
from core.voice_profiles import AUDIO_CACHE_DIR, PYTHON_VOICE, voice_manager
from security.policy_engine import policy_engine
from storage.audit_logger import audit_logger

logger = logging.getLogger("jarvis.voice_session")

WHISPER_URL = "http://127.0.0.1:8178"
WHISPER_SERVER_SCRIPT = Path(r"C:\Users\Akshay aravind .rv\operation_jarvis\scripts\whisper_server.py")
MIC_CAPTURE_SCRIPT = Path(r"C:\Users\Akshay aravind .rv\operation_jarvis\scripts\mic_capture.py")


class VoiceState(str, enum.Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    LISTENING_FOR_COMMAND = "LISTENING_FOR_COMMAND"
    TRANSCRIBING = "TRANSCRIBING"
    PROCESSING_COMMAND = "PROCESSING_COMMAND"
    EXECUTING_COMMAND = "EXECUTING_COMMAND"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
    DICTATION_ACTIVE = "DICTATION_ACTIVE"
    DICTATION_PAUSED = "DICTATION_PAUSED"
    STOPPING = "STOPPING"
    ERROR = "ERROR"


class VoiceSessionController:
    def __init__(self):
        self._lock = threading.Lock()
        self._turn_lock = threading.Lock()
        self._active: bool = False
        self._mode: str = "browser"
        self._state: VoiceState = VoiceState.IDLE
        self._epoch: int = 0
        self._last_transcript: str = ""
        self._last_reply: str = ""
        self._last_intent: str = ""
        self._last_task_state: str = ""
        self._last_error: str = ""
        self._last_latencies: Dict[str, float] = {}
        self._turn_count: int = 0
        self._speaking_until: float = 0.0
        self._worker_thread: Optional[threading.Thread] = None
        # Dictation state (explicitly separated from command mode)
        self._dictation_active: bool = False
        self._dictation_paused: bool = False
        self._dictation_target_app: str = "notepad"
        self._dictation_target_hwnd: Optional[int] = None
        self._dictation_last_chunk: str = ""
        self._dictation_insert_count: int = 0
        self._dictation_duplicate_suppressed: int = 0
        self._dictation_last_metrics: Dict[str, Any] = {}

    def ensure_whisper_ready(self, timeout_sec: float = 15.0) -> bool:
        """Checks 127.0.0.1:8178/health and launches whisper_server.py if offline."""
        try:
            r = httpx.get(f"{WHISPER_URL}/health", timeout=1.5)
            if r.status_code == 200 and r.json().get("status") == "ok":
                return True
        except Exception:
            pass

        if not PYTHON_VOICE.exists() or not WHISPER_SERVER_SCRIPT.exists():
            return False

        try:
            subprocess.Popen(
                [str(PYTHON_VOICE), str(WHISPER_SERVER_SCRIPT)],
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
            deadline = time.time() + timeout_sec
            while time.time() < deadline:
                time.sleep(0.4)
                try:
                    r = httpx.get(f"{WHISPER_URL}/health", timeout=1.0)
                    if r.status_code == 200 and r.json().get("status") == "ok":
                        return True
                except Exception:
                    pass
        except Exception as exc:
            logger.error(f"Failed to launch whisper_server.py: {exc}")
        return False

    def get_audio_devices(self) -> Dict[str, Any]:
        """Checks available microphone & speaker devices without failing if headless."""
        if not PYTHON_VOICE.exists():
            return {"ok": False, "mic_available": False, "error": "Voice runtime missing"}
        try:
            res = subprocess.run(
                [
                    str(PYTHON_VOICE),
                    "-c",
                    (
                        "import json, sounddevice as sd; "
                        "inp=sd.query_devices(kind='input')['name']; "
                        "out=sd.query_devices(kind='output')['name']; "
                        "print(json.dumps({'input': inp, 'output': out}))"
                    ),
                ],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if res.returncode == 0 and res.stdout.strip():
                import json
                info = json.loads(res.stdout.strip())
                return {"ok": True, "mic_available": True, "input_device": info.get("input"), "output_device": info.get("output")}
        except Exception as exc:
            return {"ok": False, "mic_available": False, "error": str(exc)}
        return {"ok": False, "mic_available": False, "error": "No input device detected"}

    def get_status(self) -> Dict[str, Any]:
        whisper_ok = False
        try:
            r = httpx.get(f"{WHISPER_URL}/health", timeout=1.0)
            whisper_ok = r.status_code == 200
        except Exception:
            pass
        active_model = self._get_active_model_id()
        active_profile = voice_manager.get_profile_for_model(active_model)
        return {
            "ok": True,
            "session_active": self._active,
            "dictation_active": self._dictation_active,
            "dictation_paused": self._dictation_paused,
            "dictation_target_app": self._dictation_target_app,
            "dictation_target_hwnd": self._dictation_target_hwnd,
            "dictation_insert_count": self._dictation_insert_count,
            "dictation_duplicate_suppressed": self._dictation_duplicate_suppressed,
            "dictation_last_metrics": dict(self._dictation_last_metrics),
            "mode": self._mode,
            "state": self._state.value,
            "epoch": self._epoch,
            "turn_count": self._turn_count,
            "whisper_ready": whisper_ok,
            "tts_engine": "kokoro-onnx-int8",
            "tts_profile": active_profile,
            "tts_voice": "0.65 am_fenrir + 0.35 am_onyx" if active_profile == "ULTRON" else "bm_george",
            "active_model": active_model,
            "voice_output_enabled": voice_manager.is_voice_enabled(),
            "last_transcript": self._last_transcript,
            "last_reply": self._last_reply,
            "last_intent": self._last_intent,
            "last_task_state": self._last_task_state,
            "last_error": self._last_error,
            "last_latencies_ms": dict(self._last_latencies),
            "echo_guard_active": time.time() < self._speaking_until,
        }

    def _get_active_model_id(self) -> str:
        try:
            active_file = Path(r"C:\Users\Akshay aravind .rv\operation_jarvis\data\active_model.json")
            if active_file.exists():
                import json
                data = json.loads(active_file.read_text(encoding="utf-8"))
                return str(data.get("active_model") or data.get("model") or "qwen")
        except Exception:
            pass
        return "qwen"

    def start_session(self, mode: str = "browser") -> Dict[str, Any]:
        if policy_engine.is_emergency_stopped():
            return {"ok": False, "state": VoiceState.ERROR.value, "error": "EMERGENCY STOP ACTIVE."}

        whisper_ok = self.ensure_whisper_ready()
        if not whisper_ok:
            self._state = VoiceState.ERROR
            self._last_error = "Local Faster-Whisper service is unavailable."
            return {"ok": False, "state": self._state.value, "error": self._last_error}

        with self._lock:
            self._epoch += 1
            self._active = True
            self._mode = mode if mode in ("browser", "workstation") else "browser"
            self._state = VoiceState.LISTENING
            self._last_error = ""
            epoch = self._epoch

        audit_logger.log_event(
            task_id="voice_session",
            event_type="voice_session_started",
            details={"mode": self._mode, "epoch": epoch},
        )

        if self._mode == "workstation":
            self._worker_thread = threading.Thread(
                target=self._workstation_loop,
                args=(epoch,),
                daemon=True,
                name=f"JarvisVoiceLoop-{epoch}",
            )
            self._worker_thread.start()

        return self.get_status()

    def stop_session(self, reason: str = "User stopped voice session.") -> Dict[str, Any]:
        with self._lock:
            self._epoch += 1
            self._active = False
            self._state = VoiceState.IDLE
            self._speaking_until = 0.0

        try:
            voice_manager.stop_playback()
        except Exception:
            pass

        audit_logger.log_event(
            task_id="voice_session",
            event_type="voice_session_stopped",
            details={"reason": reason, "epoch": self._epoch},
        )
        return self.get_status()

    def toggle_session(self, mode: str = "browser") -> Dict[str, Any]:
        if self._active:
            return self.stop_session("Second tap toggle")
        return self.start_session(mode=mode)

    def notify_playback_finished(self) -> Dict[str, Any]:
        with self._lock:
            self._speaking_until = time.time() + 0.25
            if self._active:
                self._state = VoiceState.LISTENING
            else:
                self._state = VoiceState.IDLE
        return self.get_status()

    def transcribe_wav_bytes(self, wav_bytes: bytes, language: str = "en") -> str:
        if not self.ensure_whisper_ready():
            raise RuntimeError("Local Faster-Whisper adapter is offline.")
        resp = httpx.post(
            f"{WHISPER_URL}/inference",
            files={"file": ("utterance.wav", wav_bytes, "audio/wav")},
            data={"language": language},
            timeout=30.0,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Faster-Whisper returned HTTP {resp.status_code}")
        return str(resp.json().get("text") or "").strip()

    def process_audio_turn(
        self,
        wav_bytes: bytes,
        language: str = "en",
        play_on_host: bool = False,
        synthesize_audio: bool = True,
    ) -> Dict[str, Any]:
        """
        Processes a single voice utterance WAV through:
        Echo gate -> Faster-Whisper -> IntentRouter -> Kokoro TTS.
        Prevents duplicate concurrent turns and respects epoch cancellation.
        """
        if not self._active:
            return {"ok": False, "state": self._state.value, "error": "Voice session is not active."}

        if time.time() < self._speaking_until:
            return {"ok": True, "ignored": True, "reason": "Echo prevention guard active.", "state": self._state.value}

        if not self._turn_lock.acquire(blocking=False):
            return {"ok": True, "ignored": True, "reason": "Another voice turn is already processing.", "state": self._state.value}

        turn_epoch = self._epoch
        t_start = time.time()
        try:
            self._state = VoiceState.TRANSCRIBING
            t_stt0 = time.time()
            transcript = self.transcribe_wav_bytes(wav_bytes, language=language)
            stt_ms = round((time.time() - t_stt0) * 1000.0, 1)

            if turn_epoch != self._epoch or not self._active:
                return {"ok": False, "cancelled": True, "state": VoiceState.IDLE.value}

            # Ignore empty or Whisper hallucinated silence artifacts
            if not transcript or transcript.lower().strip(".!? ") in ("", "you", "thank you", "thanks for watching"):
                self._state = VoiceState.LISTENING if self._active else VoiceState.IDLE
                return {
                    "ok": True,
                    "empty": True,
                    "transcript": "",
                    "state": self._state.value,
                    "session_active": self._active,
                    "latencies_ms": {"stt_ms": stt_ms},
                }

            self._last_transcript = transcript
            self._state = VoiceState.THINKING

            t_llm0 = time.time()
            routed = intent_router.route_and_execute(transcript, allow_desktop_observation=True)
            llm_ms = round((time.time() - t_llm0) * 1000.0, 1)

            if turn_epoch != self._epoch:
                return {"ok": False, "cancelled": True, "state": VoiceState.IDLE.value}

            reply = str(routed.get("reply") or "Done.").strip()
            self._last_reply = reply
            self._last_intent = str(routed.get("intent") or "")
            self._last_task_state = str(routed.get("task_state") or "")
            self._turn_count += 1

            # Check if utterance commanded session stop
            if routed.get("stop_session"):
                tts_info = self._synthesize_reply(reply, play_on_host=play_on_host) if synthesize_audio else {}
                self.stop_session("Voice stop command")
                return {
                    "ok": True,
                    "session_active": False,
                    "stop_session": True,
                    "state": VoiceState.IDLE.value,
                    "transcript": transcript,
                    "reply": reply,
                    "intent": self._last_intent,
                    "task_state": self._last_task_state,
                    "audio_url": tts_info.get("audio_url"),
                    "latencies_ms": {"stt_ms": stt_ms, "llm_ms": llm_ms, "tts_ms": tts_info.get("tts_ms", 0.0)},
                }

            self._state = VoiceState.SPEAKING
            tts_info: Dict[str, Any] = {}
            if synthesize_audio and reply:
                tts_info = self._synthesize_reply(reply, play_on_host=play_on_host)

            total_ms = round((time.time() - t_start) * 1000.0, 1)
            self._last_latencies = {
                "stt_ms": stt_ms,
                "llm_ms": llm_ms,
                "tts_ms": tts_info.get("tts_ms", 0.0),
                "total_ms": total_ms,
            }

            if play_on_host or not tts_info.get("audio_url"):
                self._speaking_until = time.time() + 0.3
                self._state = VoiceState.LISTENING if self._active else VoiceState.IDLE

            return {
                "ok": routed.get("ok", True),
                "session_active": self._active,
                "state": self._state.value,
                "transcript": transcript,
                "reply": reply,
                "intent": self._last_intent,
                "task_state": self._last_task_state,
                "action_result": routed.get("action_result"),
                "audio_url": tts_info.get("audio_url"),
                "latencies_ms": dict(self._last_latencies),
            }
        except Exception as exc:
            self._last_error = str(exc)
            self._state = VoiceState.LISTENING if self._active else VoiceState.IDLE
            return {
                "ok": False,
                "session_active": self._active,
                "state": self._state.value,
                "error": str(exc),
            }
        finally:
            self._turn_lock.release()

    def _synthesize_reply(self, text: str, play_on_host: bool = False) -> Dict[str, Any]:
        t0 = time.time()
        model_id = self._get_active_model_id()
        try:
            tts_res = voice_manager.speak(text[:450], model_id=model_id, play=play_on_host, async_play=False)
            tts_ms = round((time.time() - t0) * 1000.0, 1)
            wav_path = tts_res.get("wav_path")
            audio_url = None
            if wav_path and Path(wav_path).exists():
                audio_url = f"/api/v1/voice/session/audio/{Path(wav_path).name}"
            return {"ok": tts_res.get("ok", False), "audio_url": audio_url, "tts_ms": tts_ms}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "tts_ms": round((time.time() - t0) * 1000.0, 1)}

    def _workstation_loop(self, epoch: int) -> None:
        """Continuous local microphone loop for headless/workstation one-tap mode."""
        while self._active and self._epoch == epoch:
            if time.time() < self._speaking_until:
                time.sleep(0.1)
                continue
            self._state = VoiceState.LISTENING
            tmp_wav = os.path.join(tempfile.gettempdir(), f"jarvis_mic_{epoch}_{int(time.time()*1000)}.wav")
            try:
                proc = subprocess.run(
                    [str(PYTHON_VOICE), str(MIC_CAPTURE_SCRIPT), tmp_wav],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                if not self._active or self._epoch != epoch:
                    break
                if proc.returncode == 0 and os.path.exists(tmp_wav):
                    with open(tmp_wav, "rb") as f:
                        wav_bytes = f.read()
                    self.process_audio_turn(wav_bytes, play_on_host=True, synthesize_audio=True)
                elif proc.returncode == 3:
                    self._last_error = proc.stderr.strip() or "Microphone device error"
                    self._state = VoiceState.ERROR
                    time.sleep(1.5)
            except Exception as exc:
                self._last_error = str(exc)
                time.sleep(1.0)
            finally:
                if os.path.exists(tmp_wav):
                    try:
                        os.remove(tmp_wav)
                    except Exception:
                        pass


    # =========================================================================
    # Explicit Dictation Mode (Speech -> Target App Text, NOT Commands/Tools)
    # =========================================================================

    def start_dictation(self, target_app: str = "notepad") -> Dict[str, Any]:
        if policy_engine.is_emergency_stopped():
            return {"ok": False, "state": VoiceState.ERROR.value, "error": "EMERGENCY STOP ACTIVE."}
        from core.app_registry import app_registry
        launch = app_registry.open_application(target_app, reuse_existing=True, focus=True)
        if not launch.get("ok"):
            self._state = VoiceState.ERROR
            self._last_error = launch.get("error", f"Could not open dictation target '{target_app}'.")
            return {"ok": False, "state": self._state.value, "error": self._last_error}
        hwnd = launch.get("hwnd")
        with self._lock:
            self._epoch += 1
            self._dictation_active = True
            self._dictation_paused = False
            self._dictation_target_app = launch.get("app_id", target_app)
            self._dictation_target_hwnd = hwnd
            self._dictation_last_chunk = ""
            self._mode = "dictation"
            self._state = VoiceState.DICTATION_ACTIVE
        audit_logger.log_event(
            task_id="voice_dictation",
            event_type="dictation_started",
            details={"target_app": self._dictation_target_app, "hwnd": hwnd},
        )
        return {
            "ok": True,
            "state": self._state.value,
            "target_app": launch.get("app", target_app),
            "target_hwnd": hwnd,
            "whisper_ready": self.ensure_whisper_ready(timeout_sec=10.0),
            "message": f"Dictation active targeting {launch.get('app', target_app)}. Spoken words will be inserted as text, not commands.",
        }

    def pause_dictation(self) -> Dict[str, Any]:
        with self._lock:
            if not self._dictation_active:
                return {"ok": False, "state": self._state.value, "error": "Dictation is not active."}
            self._dictation_paused = True
            self._state = VoiceState.DICTATION_PAUSED
        return {"ok": True, "state": self._state.value, "message": "Dictation paused."}

    def resume_dictation(self) -> Dict[str, Any]:
        with self._lock:
            if not self._dictation_active:
                return {"ok": False, "state": self._state.value, "error": "Dictation is not active."}
            self._dictation_paused = False
            self._state = VoiceState.DICTATION_ACTIVE
        return {"ok": True, "state": self._state.value, "message": "Dictation resumed."}

    def stop_dictation(self, reason: str = "User stopped dictation") -> Dict[str, Any]:
        with self._lock:
            self._epoch += 1
            self._dictation_active = False
            self._dictation_paused = False
            self._dictation_target_hwnd = None
            self._dictation_last_chunk = ""
            self._state = VoiceState.IDLE
            if self._mode == "dictation":
                self._mode = "browser"
        audit_logger.log_event(
            task_id="voice_dictation",
            event_type="dictation_stopped",
            details={"reason": reason},
        )
        return {"ok": True, "state": self._state.value, "message": "Dictation stopped."}

    def dictate_wav_bytes(
        self,
        wav_bytes: bytes,
        target_app: Optional[str] = None,
        target_hwnd: Optional[int] = None,
        language: str = "en",
        insert_into_target: bool = True,
        verify_readback: bool = True,
    ) -> Dict[str, Any]:
        """
        Dictation pipeline: Audio WAV -> Faster-Whisper (CPU INT8, local) -> Dedup ->
        Verified target-window text insertion -> Optional UIA readback.
        NEVER executes intent_router or TTS! Dictated speech is strictly data.
        """
        if not self._dictation_active and not target_hwnd:
            return {"ok": False, "state": self._state.value, "error": "Dictation is not active."}
        if self._dictation_paused:
            return {"ok": True, "paused": True, "inserted": False, "state": VoiceState.DICTATION_PAUSED.value}
        if time.time() < self._speaking_until:
            return {"ok": True, "ignored": True, "reason": "Echo guard active.", "inserted": False}

        t0 = time.time()
        t_stt0 = time.time()
        try:
            transcript = self.transcribe_wav_bytes(wav_bytes, language=language)
        except Exception as exc:
            self._last_error = str(exc)
            return {"ok": False, "state": VoiceState.ERROR.value, "error": f"Transcription failed: {exc}"}
        stt_ms = round((time.time() - t_stt0) * 1000.0, 1)

        return self.dictate_transcript(transcript, target_app, target_hwnd, insert_into_target,
                                      verify_readback, stt_ms, t0)

    @property
    def dictation_active(self) -> bool:
        return self._dictation_active

    def dictate_transcript(self, transcript: str, target_app=None, target_hwnd=None,
                          insert_into_target=True, verify_readback=True, stt_ms=0.0, t0=None):
        """Insert previously transcribed local audio under the same target and pause checks."""
        if not self._dictation_active and not target_hwnd:
            return {"ok": False, "error": "Dictation is not active."}
        if self._dictation_paused or time.time() < self._speaking_until:
            return {"ok": True, "paused": True, "inserted": False}
        if t0 is None:
            t0 = time.time()
        cleaned = (transcript or "").strip()
        if not cleaned or cleaned.lower().strip(".!? ") in ("", "you", "thank you", "thanks for watching"):
            return {"ok": True, "empty": True, "transcript": "", "inserted": False, "stt_ms": stt_ms}

        # Duplicate suppression against immediate previous partial/final chunk
        norm = " ".join(cleaned.lower().split())
        if norm == self._dictation_last_chunk:
            self._dictation_duplicate_suppressed += 1
            return {
                "ok": True,
                "duplicate_suppressed": True,
                "transcript": cleaned,
                "inserted": False,
                "stt_ms": stt_ms,
            }
        self._dictation_last_chunk = norm
        self._last_transcript = cleaned

        if not insert_into_target:
            return {
                "ok": True,
                "mode": "dictation",
                "transcript": cleaned,
                "inserted": False,
                "stt_ms": stt_ms,
                "total_ms": round((time.time() - t0) * 1000.0, 1),
            }

        from core.desktop_controller import desktop_controller
        hwnd = target_hwnd or self._dictation_target_hwnd
        app_id = target_app or self._dictation_target_app
        if not hwnd and app_id:
            hwnd = desktop_controller._find_app_hwnd_exact(app_id)
        if not hwnd:
            self._dictation_paused = True
            self._state = VoiceState.DICTATION_PAUSED
            return {
                "ok": False,
                "paused": True,
                "state": self._state.value,
                "transcript": cleaned,
                "inserted": False,
                "error": "Target window is no longer available; dictation paused safely.",
            }

        t_ins0 = time.time()
        to_insert = cleaned if cleaned.endswith((" ", "\n")) else cleaned + " "
        ins_res = desktop_controller.send_unicode_text_verified(hwnd, to_insert, char_delay_ms=12)
        ins_ms = round((time.time() - t_ins0) * 1000.0, 1)

        if not ins_res.get("ok"):
            if ins_res.get("wrong_window_prevented"):
                self._dictation_paused = True
                self._state = VoiceState.DICTATION_PAUSED
            return {
                "ok": False,
                "state": self._state.value,
                "transcript": cleaned,
                "inserted": False,
                "insert_result": ins_res,
                "stt_ms": stt_ms,
                "insert_ms": ins_ms,
            }

        readback_ok = None
        readback_preview = ""
        if verify_readback:
            uia = desktop_controller.read_uia_text(hwnd, automation_id=None, timeout=6)
            if uia.get("ok"):
                readback_preview = uia.get("text", "")[:200]
                readback_ok = " ".join(cleaned.split()).lower() in " ".join(readback_preview.split()).lower()

        self._dictation_insert_count += 1
        metrics = {
            "stt_ms": stt_ms,
            "insert_ms": ins_ms,
            "total_ms": round((time.time() - t0) * 1000.0, 1),
            "readback_verified": readback_ok,
        }
        self._dictation_last_metrics = metrics
        return {
            "ok": True,
            "mode": "dictation",
            "state": self._state.value,
            "transcript": cleaned,
            "inserted": True,
            "target_hwnd": hwnd,
            "readback_verified": readback_ok,
            "readback_preview": readback_preview,
            "metrics": metrics,
        }

voice_session = VoiceSessionController()
