"""
Localhost-only Whisper HTTP Adapter for Operation JARVIS + OpenSky.

Reuses the existing Faster-Whisper (CPU INT8) installation in LOCAL_AI_MEMORY\.venv_voice
using pure Python stdlib ThreadingHTTPServer (zero extra dependencies, 0 MiB VRAM).

Exposes OpenSky's expected whisper.cpp-compatible endpoints on 127.0.0.1:8178:
- GET /health -> {"status": "ok", "engine": "faster-whisper"}
- POST /inference -> multipart/form-data WAV -> {"text": "..."}
"""
import email.parser
import email.policy
import json
import os
import sys
import tempfile

# Keep Faster-Whisper strictly offline using cached local model files
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

MEMORY_ROOT = Path(r"C:\Users\Akshay aravind .rv\LOCAL_AI_MEMORY")
if str(MEMORY_ROOT) not in sys.path:
    sys.path.insert(0, str(MEMORY_ROOT))

from engine.voice.stt_engine import WhisperSTT

HOST = "127.0.0.1"
PORT = 8178
MAX_AUDIO_BYTES = 15 * 1024 * 1024

_stt_model: Optional[WhisperSTT] = None


def get_stt() -> WhisperSTT:
    global _stt_model
    if _stt_model is None:
        _stt_model = WhisperSTT(model_size="tiny", device="cpu", compute_type="int8")
    return _stt_model


def _parse_multipart(content_type: str, body: bytes):
    """Parses multipart/form-data using Python stdlib email.parser."""
    raw = b"Content-Type: " + content_type.encode("latin-1") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(raw)
    audio_bytes = None
    language = "en"
    if msg.is_multipart():
        for part in msg.iter_parts():
            disp = part.get("Content-Disposition", "")
            if 'name="file"' in disp:
                audio_bytes = part.get_payload(decode=True)
            elif 'name="language"' in disp:
                val = part.get_content()
                if isinstance(val, str) and val.strip():
                    language = val.strip()
    return audio_bytes, language


class WhisperHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return  # Suppress noisy access logs

    def _send_json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _check_loopback(self) -> bool:
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            self._send_json(403, {"error": "Loopback access only."})
            return False
        return True

    def do_GET(self):
        if not self._check_loopback():
            return
        if self.path == "/health":
            stt = get_stt()
            self._send_json(200, {
                "status": "ok",
                "engine": "faster-whisper",
                "model_size": stt.model_size,
                "device": stt.device,
            })
            return
        self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        if not self._check_loopback():
            return
        if self.path != "/inference":
            self._send_json(404, {"error": "Not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"error": "Invalid Content-Length"})
            return

        if length <= 0 or length > MAX_AUDIO_BYTES:
            self._send_json(400, {"error": "Invalid or oversized audio payload."})
            return

        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type.lower():
            self._send_json(400, {"error": "Expected multipart/form-data"})
            return

        body = self.rfile.read(length)
        audio_bytes, language = _parse_multipart(content_type, body)
        if not audio_bytes:
            self._send_json(400, {"error": "Missing WAV file field."})
            return

        lang = None if not language or language == "auto" else language
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tf.write(audio_bytes)
                tmp_path = tf.name
            text, detected_lang, prob = get_stt().transcribe_file(tmp_path, language=lang)
            self._send_json(200, {
                "text": text,
                "language": detected_lang,
                "language_probability": round(float(prob), 4),
            })
        except Exception as exc:
            self._send_json(500, {"error": f"Transcription failed: {exc}"})
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass


def main():
    get_stt()
    server = ThreadingHTTPServer((HOST, PORT), WhisperHandler)
    server.serve_forever()


if __name__ == "__main__":
    main()
