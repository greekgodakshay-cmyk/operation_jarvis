"""
Voice Profile Management CLI for Operation JARVIS.
Commands:
  python cli/jarvis_voice.py status
  python cli/jarvis_voice.py jarvis
  python cli/jarvis_voice.py ultron
  python cli/jarvis_voice.py test [profile]
  python cli/jarvis_voice.py stop
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.voice_profiles import voice_manager

def print_header(title: str):
    print("\n" + "=" * 60)
    print(f"  OPERATION JARVIS — {title}")
    print("=" * 60)

def cmd_toggle():
    current = voice_manager.is_voice_enabled()
    new_state = not current
    res = voice_manager.set_voice_enabled(new_state)
    state_str = "ENABLED" if new_state else "DISABLED"
    print("\n" + "=" * 60)
    print(f"[OK] Voice output is now {state_str}.")
    if new_state:
        print("     Qwen/JARVIS responses will be spoken using fixed profile (JARVIS).")
    else:
        print("     Responses will be text-only.")
    print("=" * 60 + "\n")

def cmd_set_enabled(enabled: bool):
    res = voice_manager.set_voice_enabled(enabled)
    print("\n" + "=" * 60)
    if res.get("ok"):
        print(f"[OK] {res['message']}")
        if enabled:
            print("     Spoken responses enabled for active model (Qwen -> JARVIS, Bonsai -> ULTRON).")
        else:
            print("     Responses will be text-only.")
    else:
        print(f"[ERR] Failed to enable voice output:")
        print(f"      {res.get('message')}")
    print("=" * 60 + "\n")

def cmd_status():
    print_header("VOICE PROFILE STATUS")
    info = voice_manager.list_profiles("qwen")
    dev = voice_manager.get_audio_device()
    print("Fixed Model-to-Voice Bindings:")
    print("  * Qwen 3.5 9B          -> JARVIS (bm_george, British, 1.0x)")
    print("  * Ternary Bonsai 2-27B -> ULTRON (0.65 am_fenrir + 0.35 am_onyx, metallic DSP, 0.92x)")
    print(f"\nCurrent Engine (JARVIS): FIXED to JARVIS profile")
    print(f"Voice Output:            {'ENABLED' if info['voice_enabled'] else 'DISABLED'}")
    print(f"Audio Device:            {dev}")
    print("\nAvailable Profiles:")
    for key, p in info["profiles"].items():
        tag = " [FIXED: JARVIS]" if key == "JARVIS" else " [FIXED: BONSAI]"
        print(f"\n* {p['name']}{tag}")
        print(f"  Model Binding: {p.get('model_binding', key)}")
        print(f"  Engine:        {p['engine']}")
        print(f"  Voice Blend:   {p['voice']}")
        print(f"  Speech Rate:   {p['speed']}x")
        print(f"  Description:   {p['description']}")
    print("\n" + "=" * 60 + "\n")

def cmd_set_profile(name: str):
    print_header("VOICE SWITCH REJECTED")
    print("Voice is fixed per model. Bonsai = ULTRON, Qwen = JARVIS.")
    print("=" * 60 + "\n")

def cmd_test(profile: str = None):
    p = (profile or "JARVIS").upper()
    print_header(f"VOICE PIPELINE TEST (3-STAGE VERIFICATION): {p}")
    model_id = "bonsai" if p == "ULTRON" else "qwen"
    print(f"Model ID:         {model_id}")
    print(f"Assigned Profile: {p}")
    print("Executing pipeline...")

    res = voice_manager.test_voice(model_id=model_id)
    sa = res.get("stage_a", {})
    sb = res.get("stage_b", {})
    sc = res.get("stage_c", {})

    print(f"\nSTAGE A [TTS Generation]: {'SUCCESS' if sa.get('success') else 'FAILED'}")
    print(f"  WAV Path:  {sa.get('wav_path')}")
    print(f"  File Size: {sa.get('size_bytes')} bytes")
    if sa.get("error"):
        print(f"  Error:     {sa.get('error')}")

    print(f"\nSTAGE B [File Validity]:  {'SUCCESS' if sb.get('success') else 'FAILED'}")
    print(f"  Duration:    {sb.get('duration_seconds')} seconds")
    print(f"  Sample Rate: {sb.get('sample_rate')} Hz")
    print(f"  Channels:    {sb.get('channels')}")
    if sb.get("error"):
        print(f"  Error:       {sb.get('error')}")

    print(f"\nSTAGE C [Playback]:       {'SUCCESS' if sc.get('success') else 'FAILED'}")
    print(f"  Device:      {sc.get('device')}")
    print(f"  Result Code: {sc.get('return_code')} ({'Success' if sc.get('success') else 'Failed'})")
    if sc.get("error"):
        print(f"  Error:       {sc.get('error')}")

    print("\n" + "-" * 60)
    if res.get("delivered"):
        print("RESULT: Voice delivered successfully through Stage C.")
    else:
        print(f"RESULT: Voice delivery FAILED at {res.get('stage_failed', 'UNKNOWN STAGE')}.")
    print("=" * 60 + "\n")

def cmd_stop():
    voice_manager.stop_playback()
    print("[OK] Active audio playback halted.")

def main():
    if len(sys.argv) < 2:
        cmd_status()
        return

    raw = sys.argv[1].strip()
    if raw.startswith("/"):
        raw = raw.lstrip("/")

    sub = raw.lower()
    if not sub or sub in ["voice", "status", "st", "-s", "help", "-h"]:
        cmd_status()
    elif sub in ["on", "enable", "start", "1", "true"]:
        cmd_set_enabled(True)
    elif sub in ["off", "disable", "stop_voice", "0", "false"]:
        cmd_set_enabled(False)
    elif sub in ["jarvis", "j", "british"]:
        cmd_set_profile("JARVIS")
    elif sub in ["ultron", "u"]:
        cmd_set_profile("ULTRON")
    elif sub in ["test", "t", "verify", "diag"]:
        target = sys.argv[2] if len(sys.argv) > 2 else "ULTRON"
        cmd_test(target)
    elif sub in ["stop"]:
        cmd_stop()
    else:
        print(f"Unknown command: '{raw}'")
        print("Usage: jarvis-voice [/voice | on | off | test | status | stop]")
        sys.exit(1)

if __name__ == "__main__":
    main()
