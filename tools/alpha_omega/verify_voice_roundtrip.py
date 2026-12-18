"""Synthetic voice roundtrip: Kokoro JARVIS + ULTRON synthesis and Faster-Whisper STT test."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
VOICE_PY = Path(r"C:\Users\Akshay aravind .rv\LOCAL_AI_MEMORY\.venv_voice\Scripts\python.exe")
KOKORO_SCRIPT = REPO_ROOT / "scripts" / "kokoro_tts.py"
ULTRON_SCRIPT = REPO_ROOT / "scripts" / "ultron_tts.py"
WHISPER_SCRIPT = REPO_ROOT / "scripts" / "whisper_server.py"


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="ao_voice_") as tmp:
        tmp_dir = Path(tmp)
        jarvis_wav = tmp_dir / "jarvis.wav"
        ultron_wav = tmp_dir / "ultron.wav"

        # 1. Synthesize JARVIS (bm_george, 1.0)
        t0 = time.perf_counter()
        r_j = subprocess.run(
            [str(VOICE_PY), str(KOKORO_SCRIPT), "Operation Jarvis system check.", str(jarvis_wav), "bm_george", "1.0"],
            capture_output=True, text=True, timeout=30,
        )
        assert r_j.returncode == 0 and jarvis_wav.exists() and jarvis_wav.stat().st_size > 1000, r_j.stderr
        jarvis_ms = round((time.perf_counter() - t0) * 1000, 1)

        # 2. Synthesize ULTRON (0.65 am_fenrir + 0.35 am_onyx, 0.92 + DSP)
        t1 = time.perf_counter()
        r_u = subprocess.run(
            [str(VOICE_PY), str(ULTRON_SCRIPT), "Ultron online.", str(ultron_wav), "--speed", "0.92"],
            capture_output=True, text=True, timeout=30,
        )
        assert r_u.returncode == 0 and ultron_wav.exists() and ultron_wav.stat().st_size > 1000, r_u.stderr
        ultron_ms = round((time.perf_counter() - t1) * 1000, 1)

        # 3. Start Whisper HTTP server briefly, test /health and /inference on jarvis.wav, then terminate owned PID
        proc = subprocess.Popen(
            [str(VOICE_PY), str(WHISPER_SCRIPT)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            ready = False
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"whisper_server exited prematurely ({proc.returncode})")
                try:
                    rh = httpx.get("http://127.0.0.1:8178/health", timeout=1.0, trust_env=False)
                    if rh.status_code == 200 and rh.json().get("status") == "ok":
                        ready = True
                        health_data = rh.json()
                        break
                except Exception:
                    pass
                time.sleep(0.3)
            assert ready, "Whisper server did not become healthy within 20s"

            t2 = time.perf_counter()
            with open(jarvis_wav, "rb") as f:
                ri = httpx.post(
                    "http://127.0.0.1:8178/inference",
                    files={"file": ("jarvis.wav", f, "audio/wav")},
                    data={"language": "en"},
                    timeout=30.0,
                    trust_env=False,
                )
            assert ri.status_code == 200, ri.text
            stt_data = ri.json()
            stt_ms = round((time.perf_counter() - t2) * 1000, 1)
            print(json.dumps({
                "ok": True,
                "jarvis_wav_bytes": jarvis_wav.stat().st_size,
                "jarvis_tts_ms": jarvis_ms,
                "ultron_wav_bytes": ultron_wav.stat().st_size,
                "ultron_tts_ms": ultron_ms,
                "whisper_health": health_data,
                "stt_ms": stt_ms,
                "stt_transcript": stt_data.get("text"),
            }))
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
