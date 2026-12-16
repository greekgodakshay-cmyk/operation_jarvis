"""
Single-Utterance Microphone Capture with RMS VAD & Silence Endpointing.
Runs in LOCAL_AI_MEMORY\.venv_voice (sounddevice + soundfile + numpy).
Saves one captured utterance WAV to the specified output path and exits cleanly.
"""
import sys
import time
import numpy as np
import sounddevice as sd
import soundfile as sf


def capture_utterance(
    output_wav: str,
    sample_rate: int = 16000,
    max_duration: float = 12.0,
    silence_timeout: float = 1.2,
    energy_threshold: float = 0.015,
) -> int:
    chunk_dur = 0.1
    chunk_samples = int(sample_rate * chunk_dur)
    max_chunks = int(max_duration / chunk_dur)
    silence_chunks_needed = int(silence_timeout / chunk_dur)

    chunks = []
    speech_started = False
    silent_chunks = 0

    with sd.InputStream(samplerate=sample_rate, channels=1, dtype="float32") as stream:
        for _ in range(max_chunks):
            data, _ = stream.read(chunk_samples)
            rms = float(np.sqrt(np.mean(data ** 2)))
            chunks.append(data.copy())
            if rms > energy_threshold:
                speech_started = True
                silent_chunks = 0
            elif speech_started:
                silent_chunks += 1
                if silent_chunks >= silence_chunks_needed:
                    break

    if not speech_started or not chunks:
        return 2  # No speech detected

    audio = np.concatenate(chunks, axis=0)
    sf.write(output_wav, audio, sample_rate)
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: mic_capture.py <output_wav>", file=sys.stderr)
        sys.exit(1)
    try:
        rc = capture_utterance(sys.argv[1])
        sys.exit(rc)
    except Exception as exc:
        print(f"Mic error: {exc}", file=sys.stderr)
        sys.exit(3)
