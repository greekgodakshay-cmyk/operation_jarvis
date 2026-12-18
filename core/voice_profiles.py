"""
Voice Profile Manager for Operation JARVIS and Bonsai.
Maintains permanent, immutable model-to-voice bindings:
  - Qwen 3.5 9B -> JARVIS voice ONLY (bm_george, Kokoro, British, speed 1.0)
  - Ternary Bonsai 2-27B -> ULTRON voice ONLY (0.65 am_fenrir + 0.35 am_onyx, metallic DSP, speed 0.92x)

No runtime switching between voices is permitted. Voice output can only be toggled on or off.
"""
import json
import logging
import os
import subprocess
import uuid
import time
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger("jarvis.voice")

ROOT_DIR = Path(r"C:\Users\Akshay aravind .rv\operation_jarvis")
DATA_DIR = ROOT_DIR / "data"
AUDIO_CACHE_DIR = DATA_DIR / "audio_cache"
PROFILE_CONFIG_FILE = DATA_DIR / "voice_profile.json"

PYTHON_VOICE = Path(r"C:\Users\Akshay aravind .rv\LOCAL_AI_MEMORY\.venv_voice\Scripts\python.exe")
SCRIPT_JARVIS = ROOT_DIR / "scripts" / "kokoro_tts.py"
SCRIPT_ULTRON = ROOT_DIR / "scripts" / "ultron_tts.py"

AUDIO_CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Static, persistent model->voice map (read-only at runtime)
STATIC_MODEL_VOICE_MAP: Dict[str, str] = {
    # Qwen family -> JARVIS
    "qwen": "JARVIS",
    "qwen3.5:9b": "JARVIS",
    "qwen-batman:latest": "JARVIS",
    "qwen-text:latest": "JARVIS",
    # Bonsai family -> ULTRON
    "bonsai": "ULTRON",
    "bonsai-2-27b": "ULTRON",
    "bonsai2": "ULTRON",
    "ternary-bonsai-2-27b": "ULTRON",
}

VOICE_PROFILES: Dict[str, Dict[str, Any]] = {
    "JARVIS": {
        "name": "JARVIS (British Baseline)",
        "model_binding": "Qwen 3.5 9B",
        "engine": "Kokoro-82M ONNX",
        "voice": "bm_george",
        "speed": 1.0,
        "description": "Refined, intelligent, polite British synthetic AI delivery. Fixed binding for Qwen 3.5.",
    },
    "ULTRON": {
        "name": "ULTRON (Cold Authoritative)",
        "model_binding": "Ternary Bonsai 2-27B",
        "engine": "Kokoro-82M ONNX + Metallic Comb DSP",
        "voice": "0.65 am_fenrir + 0.35 am_onyx",
        "speed": 0.92,
        "description": "Deep, masculine, authoritative synthetic delivery with subtle metallic resonance. Fixed binding for Bonsai 2-27B.",
    }
}

class VoiceProfileManager:
    def __init__(self):
        self.config_file = PROFILE_CONFIG_FILE
        self._is_playing: bool = False
        self._playback_end_time: float = 0.0
        self._clean_config_file()

    def _prune_audio_cache(self, max_files: int = 40) -> None:
        """Retains only the newest cached WAV files to bound disk usage."""
        try:
            wavs = sorted(
                AUDIO_CACHE_DIR.glob("*.wav"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for old in wavs[max_files:]:
                old.unlink(missing_ok=True)
        except Exception:
            pass

    def _clean_config_file(self):
        """Ensures voice_profile.json contains only voice_enabled state, removing mutable active_profile."""
        try:
            if self.config_file.exists():
                data = json.loads(self.config_file.read_text(encoding="utf-8"))
                if "active_profile" in data:
                    data.pop("active_profile", None)
                    data["updated_at"] = time.time()
                    self.config_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def get_profile_for_model(self, model_id: str) -> str:
        """Derives the fixed, immutable voice profile for a given model ID."""
        m = (model_id or "").strip().lower()
        if "bonsai" in m or "ultron" in m:
            return "ULTRON"
        return "JARVIS"

    def is_playing(self) -> bool:
        """Returns True if audio playback is currently active in the process."""
        if not self._is_playing:
            return False
        if time.time() >= self._playback_end_time:
            self._is_playing = False
            return False
        return True

    def is_voice_enabled(self) -> bool:
        """Checks if voice audio output is enabled."""
        if self.config_file.exists():
            try:
                data = json.loads(self.config_file.read_text(encoding="utf-8"))
                return bool(data.get("voice_enabled", False))
            except Exception:
                pass
        return False

    def set_voice_enabled(self, enabled: bool) -> Dict[str, Any]:
        """Enables or disables voice audio output. Never changes voice profiles."""
        if enabled:
            # Pre-flight verify runtime and model assets before reporting enabled
            kokoro_model = Path(r"C:\Users\Akshay aravind .rv\LOCAL_AI_MEMORY\models\kokoro\kokoro-v0_19.int8.onnx")
            kokoro_voices = Path(r"C:\Users\Akshay aravind .rv\LOCAL_AI_MEMORY\models\kokoro\voices-v1.0.bin")
            if not kokoro_model.exists() or not kokoro_voices.exists() or not PYTHON_VOICE.exists():
                return {
                    "ok": False,
                    "voice_enabled": False,
                    "message": "Voice output cannot be enabled: Kokoro ONNX model files or Python voice runtime missing."
                }
        else:
            self.stop_playback()

        data = {}
        if self.config_file.exists():
            try:
                data = json.loads(self.config_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        data.pop("active_profile", None)  # Ensure active_profile is never stored
        data["voice_enabled"] = bool(enabled)
        data["updated_at"] = time.time()
        self.config_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        state_str = "ENABLED" if enabled else "DISABLED"
        return {"ok": True, "voice_enabled": bool(enabled), "message": f"Voice output is now {state_str}."}

    def set_active_profile(self, profile_name: str) -> Dict[str, Any]:
        """
        REJECTED: Voice is fixed per model.
        Profile switching is strictly forbidden.
        """
        msg = "Voice is fixed per model. Bonsai = ULTRON, Qwen = JARVIS."
        logger.warning(f"Rejected attempt to switch voice profile: {msg}")
        return {"ok": False, "rejected": True, "message": msg}

    def get_active_profile(self, model_id: Optional[str] = None) -> str:
        """Returns the fixed voice profile for the model (defaults to JARVIS if unspecified)."""
        return self.get_profile_for_model(model_id or "qwen")

    def list_profiles(self, current_model: str = "qwen") -> Dict[str, Any]:
        """Returns details of fixed model-to-voice bindings."""
        current_voice = self.get_profile_for_model(current_model)
        enabled = self.is_voice_enabled()
        return {
            "current_model": current_model,
            "current_voice": current_voice,
            "voice_enabled": enabled,
            "fixed_bindings": {
                "qwen": "JARVIS",
                "bonsai": "ULTRON"
            },
            "profiles": {
                "JARVIS": dict(VOICE_PROFILES["JARVIS"], is_active=(current_voice == "JARVIS")),
                "ULTRON": dict(VOICE_PROFILES["ULTRON"], is_active=(current_voice == "ULTRON"))
            }
        }

    def get_audio_device(self) -> str:
        """Queries the active system audio output device."""
        try:
            cmd = [str(PYTHON_VOICE), "-c", "import sounddevice as sd; print(sd.query_devices(kind='output')['name'])"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        except Exception:
            pass
        return "Speaker (Realtek(R) Audio)"

    def _sanitize_for_speech(self, text: str) -> str:
        """Sanitizes model output to ensure clean spoken delivery without code blocks, raw markdown, or reasoning tags."""
        import re
        if not text:
            return ""
        t = text
        # Remove think tags
        t = re.sub(r"<think>.*?</think>", "", t, flags=re.DOTALL)
        t = re.sub(r"</?think>", "", t)
        # Remove code blocks ```...```
        t = re.sub(r"```[\s\S]*?```", "", t)
        # Remove inline code `...`
        t = re.sub(r"`([^`]+)`", r"\1", t)
        # Remove markdown links [text](url) -> text
        t = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", t)
        # Remove markdown headers #, bold/italic *, underscores, etc.
        t = re.sub(r"[#*_~>]+", " ", t)
        # Remove bullet points at line starts
        t = re.sub(r"^\s*[-*+]\s+", "", t, flags=re.MULTILINE)
        # Remove multiple spaces/newlines
        t = re.sub(r"\s+", " ", t)
        return t.strip()

    def speak(
        self,
        text: str,
        model_id: str,
        play: bool = True,
        output_path: Optional[str] = None,
        async_play: bool = False
    ) -> Dict[str, Any]:
        """
        Primary TTS invocation method enforcing 3-stage verification:
        Stage A: TTS generation (WAV path + size)
        Stage B: File validity (duration > 0 and sample rate)
        Stage C: Playback (audio device used + return code/exception)
        Never claims delivered unless Stage C succeeds.
        """
        selected_profile = self.get_profile_for_model(model_id)
        return self._render_audio_3_stages(
            text,
            selected_profile,
            output_path=output_path,
            play=play,
            async_play=async_play
        )

    def synthesize(
        self,
        text: str,
        profile: Optional[str] = None,
        model_id: Optional[str] = None,
        output_path: Optional[str] = None,
        play: bool = False,
        async_play: bool = False
    ) -> Dict[str, Any]:
        """Backward-compatible synthesis bridge deriving voice strictly from model or profile."""
        if model_id:
            selected_profile = self.get_profile_for_model(model_id)
        elif profile:
            p_upper = profile.strip().upper()
            selected_profile = "ULTRON" if "ULTRON" in p_upper or "BONSAI" in p_upper else "JARVIS"
        else:
            selected_profile = "JARVIS"
        return self._render_audio_3_stages(
            text,
            selected_profile,
            output_path=output_path,
            play=play,
            async_play=async_play
        )

    def test_voice(self, model_id: str = "bonsai") -> Dict[str, Any]:
        """Generates and plays the assigned voice profile, returning Stages A/B/C diagnostics."""
        profile = self.get_profile_for_model(model_id)
        text = (
            "I am Ultron. Voice synthesis and audio pipeline calibration verified."
            if profile == "ULTRON" else
            "Good day, sir. JARVIS voice synthesis and audio pipeline calibration verified."
        )
        return self.speak(text, model_id=model_id, play=True, async_play=False)

    def _render_audio_3_stages(
        self,
        text: str,
        profile: str,
        output_path: Optional[str] = None,
        play: bool = False,
        async_play: bool = False
    ) -> Dict[str, Any]:
        import wave
        clean_text = self._sanitize_for_speech(text)
        if not clean_text:
            return {
                "ok": False,
                "delivered": False,
                "error": "No speakable text provided for speech synthesis after sanitization."
            }

        if not output_path:
            audio_id = f"voice_{uuid.uuid4().hex[:10]}"
            target_wav = AUDIO_CACHE_DIR / f"{audio_id}.wav"
        else:
            target_wav = Path(output_path)

        target_wav.parent.mkdir(parents=True, exist_ok=True)
        if target_wav.parent == AUDIO_CACHE_DIR:
            self._prune_audio_cache(max_files=40)

        # STAGE A: TTS Generation
        if profile == "ULTRON":
            cmd = [str(PYTHON_VOICE), str(SCRIPT_ULTRON), clean_text, str(target_wav)]
        else:
            cmd = [str(PYTHON_VOICE), str(SCRIPT_JARVIS), clean_text, str(target_wav), "bm_george", "1.0"]

        stage_a = {"success": False, "wav_path": str(target_wav), "size_bytes": 0, "error": None}
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if res.returncode == 0 and target_wav.exists() and target_wav.stat().st_size > 0:
                stage_a["success"] = True
                stage_a["size_bytes"] = target_wav.stat().st_size
            else:
                stage_a["error"] = f"Process returned code {res.returncode}: {res.stderr or res.stdout}"
                return {
                    "ok": False,
                    "delivered": False,
                    "stage_failed": "STAGE_A_TTS_GENERATION",
                    "stage_a": stage_a,
                    "stage_b": {"success": False, "error": "Skipped due to Stage A failure"},
                    "stage_c": {"success": False, "error": "Skipped due to Stage A failure"}
                }
        except KeyboardInterrupt:
            self.stop_playback()
            raise
        except Exception as ex:
            stage_a["error"] = str(ex)
            return {
                "ok": False,
                "delivered": False,
                "stage_failed": "STAGE_A_TTS_GENERATION",
                "stage_a": stage_a,
                "stage_b": {"success": False, "error": "Skipped due to Stage A failure"},
                "stage_c": {"success": False, "error": "Skipped due to Stage A failure"}
            }

        # STAGE B: File Validity
        stage_b = {"success": False, "duration_seconds": 0.0, "sample_rate": 0, "channels": 0, "error": None}
        try:
            with wave.open(str(target_wav), 'rb') as wf:
                channels = wf.getnchannels()
                sample_rate = wf.getframerate()
                nframes = wf.getnframes()
                duration = round(nframes / float(sample_rate), 2)
                if duration > 0 and sample_rate > 0:
                    stage_b["success"] = True
                    stage_b["duration_seconds"] = duration
                    stage_b["sample_rate"] = sample_rate
                    stage_b["channels"] = channels
                else:
                    stage_b["error"] = f"Invalid audio stream: duration={duration}s, rate={sample_rate}Hz"
        except Exception as e:
            stage_b["error"] = f"WAV header validation failed: {str(e)}"

        if not stage_b["success"]:
            return {
                "ok": False,
                "delivered": False,
                "stage_failed": "STAGE_B_FILE_VALIDITY",
                "stage_a": stage_a,
                "stage_b": stage_b,
                "stage_c": {"success": False, "error": "Skipped due to Stage B failure"}
            }

        # STAGE C: Playback
        device_name = self.get_audio_device()
        stage_c = {"success": False, "device": device_name, "return_code": -1, "error": None}
        if play:
            try:
                import winsound
                # Halt any previous playback to avoid duplicate/overlapping audio
                winsound.PlaySound(None, 0)
                if async_play:
                    winsound.PlaySound(str(target_wav), winsound.SND_FILENAME | winsound.SND_ASYNC)
                    self._is_playing = True
                    self._playback_end_time = time.time() + stage_b.get("duration_seconds", 0.0) + 0.1
                else:
                    winsound.PlaySound(str(target_wav), winsound.SND_FILENAME)
                    self._is_playing = False
                    self._playback_end_time = 0.0
                stage_c["success"] = True
                stage_c["return_code"] = 0
            except KeyboardInterrupt:
                self.stop_playback()
                raise
            except Exception as pe:
                self._is_playing = False
                self._playback_end_time = 0.0
                stage_c["error"] = f"Playback call failed: {str(pe)}"
        else:
            stage_c["success"] = True
            stage_c["return_code"] = 0
            stage_c["error"] = "Playback not requested (play=False)"

        delivered = stage_a["success"] and stage_b["success"] and stage_c["success"] and play

        return {
            "ok": stage_a["success"] and stage_b["success"] and stage_c["success"],
            "delivered": delivered,
            "profile_used": profile,
            "model_bound": "bonsai" if profile == "ULTRON" else "qwen",
            "wav_path": str(target_wav),
            "size_bytes": stage_a["size_bytes"],
            "stage_a": stage_a,
            "stage_b": stage_b,
            "stage_c": stage_c
        }

    def stop_playback(self) -> bool:
        """Immediately stops any ongoing Windows audio playback in the current process and child processes."""
        self._is_playing = False
        self._playback_end_time = 0.0
        try:
            import winsound
            winsound.PlaySound(None, 0)
        except Exception:
            pass
        cmd = [str(PYTHON_VOICE), str(SCRIPT_ULTRON), "--stop"]
        try:
            subprocess.run(cmd, capture_output=True, timeout=5)
            return True
        except Exception:
            return True

voice_manager = VoiceProfileManager()
