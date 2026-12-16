"""
ULTRON Synthetic Voice Engine for Operation JARVIS & Bonsai.
Invoked by the Python 3.11 .venv_voice runtime to render spoken responses
with a deep, authoritative, metallic-resonant synthetic AI profile.
Uses Kokoro-82M ONNX with custom voice-style blending (am_fenrir + am_onyx)
and a subtle metallic comb-filtering post-processor.
"""
import sys
import os
import argparse
from pathlib import Path
import numpy as np

def apply_ultron_metallic_dsp(audio: np.ndarray, sr: int) -> np.ndarray:
    """
    Applies subtle metallic comb filter and robotic resonance:
    - 2.2 ms delay creates a metallic frequency comb around 450 Hz
    - Controlled feedback (0.20) and subtle wet mix (0.22) retain full intelligibility
    - Normalizes peak to 0.95 to avoid digital clipping
    """
    delay_samples = int(sr * 0.0022) # 2.2 ms
    feedback = 0.20
    wet_mix = 0.22
    dry_mix = 0.88

    out = np.zeros_like(audio)
    buf = np.zeros(delay_samples)
    idx = 0
    for i in range(len(audio)):
        d = buf[idx]
        buf[idx] = audio[i] + feedback * d
        idx = (idx + 1) % delay_samples
        out[i] = dry_mix * audio[i] + wet_mix * d

    peak = np.max(np.abs(out))
    if peak > 0:
        out = (out / peak) * 0.95
    return out

def synthesize_ultron(
    text: str,
    output_path: str,
    speed: float = 0.92,
    play_after: bool = False
) -> bool:
    import kokoro_onnx
    import soundfile as sf

    model_path = r"C:\Users\Akshay aravind .rv\LOCAL_AI_MEMORY\models\kokoro\kokoro-v0_19.int8.onnx"
    voices_path = r"C:\Users\Akshay aravind .rv\LOCAL_AI_MEMORY\models\kokoro\voices-v1.0.bin"

    if not os.path.exists(model_path) or not os.path.exists(voices_path):
        print(f"Error: Kokoro models missing at {model_path}", file=sys.stderr)
        return False

    try:
        kokoro = kokoro_onnx.Kokoro(model_path, voices_path)
        style_fenrir = kokoro.get_voice_style("am_fenrir")
        style_onyx = kokoro.get_voice_style("am_onyx")
        
        # Deep authoritative blend: 65% Fenrir, 35% Onyx
        ultron_style = (0.65 * style_fenrir) + (0.35 * style_onyx)

        raw_samples, sr = kokoro.create(text, voice=ultron_style, speed=speed)
        
        # Apply metallic comb texture
        ultron_samples = apply_ultron_metallic_dsp(raw_samples, sr)

        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(out), ultron_samples, sr)

        if play_after:
            try:
                import winsound
                # Play synchronously when invoked from CLI so child process doesn't terminate before playback finishes
                winsound.PlaySound(str(out), winsound.SND_FILENAME)
            except Exception as pe:
                print(f"Playback warning: {pe}", file=sys.stderr)

        return True
    except Exception as e:
        print(f"Synthesis error: {e}", file=sys.stderr)
        return False

def stop_active_playback():
    """Immediately stops any ongoing Windows audio playback."""
    try:
        import winsound
        winsound.PlaySound(None, 0)
        return True
    except Exception:
        return False

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ULTRON Synthetic Voice Engine")
    parser.add_argument("text", nargs="?", default="", help="Text to speak")
    parser.add_argument("output", nargs="?", default="", help="Output WAV path")
    parser.add_argument("--speed", type=float, default=0.92, help="Speech speed (default 0.92)")
    parser.add_argument("--play", action="store_true", help="Play audio after synthesis")
    parser.add_argument("--stop", action="store_true", help="Stop any active playback")

    args = parser.parse_args()

    if args.stop:
        stop_active_playback()
        print("OK:PLAYBACK_STOPPED")
        sys.exit(0)

    if not args.text or not args.output:
        print("Usage: ultron_tts.py <text> <output_wav_path> [--speed 0.92] [--play] [--stop]")
        sys.exit(1)

    ok = synthesize_ultron(args.text, args.output, speed=args.speed, play_after=args.play)
    if ok:
        print(f"OK:{args.output}")
        sys.exit(0)
    else:
        sys.exit(1)
