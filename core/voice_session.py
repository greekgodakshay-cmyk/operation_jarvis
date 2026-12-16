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
    TRANSCRIBING = "TRANSCRIBING"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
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
        return {
            "ok": True,
            "session_active": self._active,
            "mode": self._mode,
            "state": self._state.value,
            "epoch": self._epoch,
            "turn_count": self._turn_count,
            "whisper_ready": whisper_ok,
            "tts_engine": "kokoro-onnx-int8",
            "tts_voice": "bm_george",
            "voice_output_enabled": voice_manager.is_voice_enabled(),
            "last_transcript": self._last_transcript,
            "last_reply": self._last_reply,
            "last_intent": self._last_intent,
            "last_task_state": self._last_task_state,
            "last_error": self._last_error,
            "last_latencies_ms": dict(self._last_latencies),
            "echo_guard_active": time.time() < self._speaking_until,
        }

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
        model_id = "qwen"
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


voice_session = VoiceSessionController()
