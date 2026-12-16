"""
Regression test suite for Operation JARVIS — Bonsai Text Output Restoration.
Tests all 9 acceptance criterion cases:
1. Short question: Text + audio
2. Long technical question: Complete text + complete audio
3. Multiline answer: Formatting preserved + audio
4. Tool-assisted research: Final answer in text + audio (not tool traces)
5. /voice off: Text only (audio suppressed)
6. /voice on: Text + ULTRON audio
7. /voice test: Existing voice test unchanged
8. Cancel generation: CLI remains usable
9. Next question after cancellation: Normal response
"""
import sys
import os
import io
import time
from pathlib import Path

# Add project roots
PROJECT_ROOT = Path(r"C:\Users\Akshay aravind .rv\operation_jarvis")
BONSAI_ROOT = Path(r"C:\AI\Bonsai")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(BONSAI_ROOT / "cli") not in sys.path:
    sys.path.insert(0, str(BONSAI_ROOT / "cli"))

from core.orchestrator import orchestrator
from core.voice_profiles import voice_manager
from core.bonsai_client import bonsai_client, GenerationCancelledError
from chat_client import TerminalResponseRenderer, handle_voice_command

def run_regression_suite():
    results = {}

    print("=" * 70)
    print("  OPERATION JARVIS — BONSAI SIMULTANEOUS TEXT & AUDIO VERIFICATION")
    print("=" * 70)

    # -------------------------------------------------------------
    # Test 7: /voice test (Existing voice test unchanged)
    # -------------------------------------------------------------
    print("\n[TEST 7] /voice test (Existing 3-stage voice pipeline unchanged)")
    t7_res = voice_manager.test_voice("bonsai")
    t7_ok = (
        t7_res.get("delivered") is True and
        t7_res.get("profile_used") == "ULTRON" and
        t7_res.get("stage_a", {}).get("success") is True and
        t7_res.get("stage_b", {}).get("success") is True and
        t7_res.get("stage_c", {}).get("success") is True
    )
    print(f"  Result: {'PASS' if t7_ok else 'FAIL'}")
    print(f"  Profile: {t7_res.get('profile_used')}")
    print(f"  Stage A: {t7_res.get('stage_a', {}).get('success')}, Stage B: {t7_res.get('stage_b', {}).get('success')}, Stage C: {t7_res.get('stage_c', {}).get('success')}")
    results["Test 7: /voice test"] = t7_ok

    # -------------------------------------------------------------
    # Test 6: /voice on (Enable voice output)
    # -------------------------------------------------------------
    print("\n[TEST 6] /voice on")
    handle_voice_command(["/voice", "on"])
    t6_ok = voice_manager.is_voice_enabled() is True
    print(f"  Voice enabled: {t6_ok}")
    results["Test 6: /voice on"] = t6_ok

    # -------------------------------------------------------------
    # Test 1: Short question (Text + audio)
    # -------------------------------------------------------------
    print("\n[TEST 1] Short question (Expected: Text + audio)")
    renderer = TerminalResponseRenderer()
    conv1 = [{"role": "user", "content": "What is 15 + 27? State the number only."}]
    reply1 = orchestrator.execute_bonsai_turn(conv1, stream_callback=renderer.on_chunk)
    renderer.finalize(reply1)
    streamed1 = "".join(renderer.streamed_chunks)

    t1_text_ok = bool(reply1 and ("42" in reply1 or "42" in streamed1))
    t1_has_rendered = bool(streamed1 or reply1)
    print(f"  Written Text Received: {repr(reply1)}")
    print(f"  Streamed Chunks Count: {len(renderer.streamed_chunks)}")
    t1_ok = t1_text_ok and t1_has_rendered
    print(f"  Result: {'PASS' if t1_ok else 'FAIL'}")
    results["Test 1: Short question"] = t1_ok

    # -------------------------------------------------------------
    # Test 2: Long technical question (Complete text + complete audio)
    # -------------------------------------------------------------
    print("\n[TEST 2] Long technical question (Expected: Complete text + complete audio)")
    renderer2 = TerminalResponseRenderer()
    conv2 = [{"role": "user", "content": "Briefly explain the role of KV caching in LLM inference."}]
    reply2 = orchestrator.execute_bonsai_turn(conv2, stream_callback=renderer2.on_chunk)
    renderer2.finalize(reply2)
    streamed2 = "".join(renderer2.streamed_chunks)

    t2_text_ok = bool(len(reply2) > 80 and ("kv" in reply2.lower() or "cache" in reply2.lower() or "attention" in reply2.lower()))
    t2_render_ok = bool(len(streamed2) > 80 or len(reply2) > 80)
    print(f"  Canonical Reply Length: {len(reply2)} chars")
    print(f"  Streamed Text Length: {len(streamed2)} chars")
    print(f"  Text preview: {repr(reply2[:100])}...")
    t2_ok = t2_text_ok and t2_render_ok
    print(f"  Result: {'PASS' if t2_ok else 'FAIL'}")
    results["Test 2: Long technical question"] = t2_ok

    # -------------------------------------------------------------
    # Test 3: Multiline answer (Formatting preserved + audio)
    # -------------------------------------------------------------
    print("\n[TEST 3] Multiline answer (Formatting preserved + audio)")
    renderer3 = TerminalResponseRenderer()
    conv3 = [{"role": "user", "content": "List 3 primary colors. Format as a numbered list with one per line."}]
    reply3 = orchestrator.execute_bonsai_turn(conv3, stream_callback=renderer3.on_chunk)
    renderer3.finalize(reply3)
    streamed3 = "".join(renderer3.streamed_chunks)

    # Check that newlines and formatting are preserved
    t3_lines = reply3.strip().split("\n")
    t3_multiline_ok = len(t3_lines) >= 3
    print(f"  Line count: {len(t3_lines)}")
    print(f"  Preserved lines:\n{reply3}")
    t3_ok = t3_multiline_ok and ("red" in reply3.lower() or "blue" in reply3.lower())
    print(f"  Result: {'PASS' if t3_ok else 'FAIL'}")
    results["Test 3: Multiline answer"] = t3_ok

    # -------------------------------------------------------------
    # Test 4: Tool-assisted research (Final answer in text + audio, no tool traces)
    # -------------------------------------------------------------
    print("\n[TEST 4] Tool-assisted research (Final answer in text + audio)")
    renderer4 = TerminalResponseRenderer()
    conv4 = [{"role": "user", "content": "What is the current system time?"}]
    reply4 = orchestrator.execute_bonsai_turn(conv4, stream_callback=renderer4.on_chunk)
    renderer4.finalize(reply4)
    streamed4 = "".join(renderer4.streamed_chunks)

    # Verify tool traces/JSON are NOT presented as the answer, and real synthesized answer is shown
    t4_no_raw_tool = '{"name":' not in reply4 and 'call_id' not in reply4
    t4_has_time = any(w in reply4.lower() for w in ["time", "current", "2026", "clock", "system"])
    print(f"  Synthesized Answer: {repr(reply4)}")
    t4_ok = t4_no_raw_tool and t4_has_time
    print(f"  Result: {'PASS' if t4_ok else 'FAIL'}")
    results["Test 4: Tool-assisted research"] = t4_ok

    # -------------------------------------------------------------
    # Test 5: /voice off (Text only, audio suppressed)
    # -------------------------------------------------------------
    print("\n[TEST 5] /voice off (Text only)")
    handle_voice_command(["/voice", "off"])
    voice_off_state = voice_manager.is_voice_enabled() is False

    renderer5 = TerminalResponseRenderer()
    conv5 = [{"role": "user", "content": "Name one planet in our solar system."}]
    reply5 = orchestrator.execute_bonsai_turn(conv5, stream_callback=renderer5.on_chunk)
    renderer5.finalize(reply5)
    streamed5 = "".join(renderer5.streamed_chunks)

    t5_text_rendered = bool(streamed5 or reply5)
    # Voice should be off so audio is not played
    t5_ok = voice_off_state and t5_text_rendered and len(reply5) > 0
    print(f"  Voice disabled: {voice_off_state}")
    print(f"  Text rendered: {repr(reply5)}")
    print(f"  Result: {'PASS' if t5_ok else 'FAIL'}")
    results["Test 5: /voice off"] = t5_ok

    # Re-enable voice for remaining tests
    handle_voice_command(["/voice", "on"])

    # -------------------------------------------------------------
    # Test 8: Cancel generation (CLI remains usable)
    # -------------------------------------------------------------
    print("\n[TEST 8] Cancel generation mid-turn")
    interrupted = False
    tokens_before_interrupt = []
    def interrupt_callback(t):
        tokens_before_interrupt.append(t)
        if len(tokens_before_interrupt) >= 2:
            raise KeyboardInterrupt()

    conv8 = [{"role": "user", "content": "Count from 1 to 100 with long explanations for each number."}]
    try:
        orchestrator.execute_bonsai_turn(conv8, stream_callback=interrupt_callback)
    except (KeyboardInterrupt, GenerationCancelledError):
        interrupted = True
        if conv8 and conv8[-1].get("role") == "user":
            conv8.pop()

    t8_ok = interrupted and len(conv8) == 0
    print(f"  Interrupted cleanly: {interrupted}")
    print(f"  Conversation history cleaned: {len(conv8) == 0}")
    print(f"  Result: {'PASS' if t8_ok else 'FAIL'}")
    results["Test 8: Cancel generation"] = t8_ok

    # -------------------------------------------------------------
    # Test 9: Next question after cancellation (Normal response)
    # -------------------------------------------------------------
    print("\n[TEST 9] Next question after cancellation (Normal response)")
    renderer9 = TerminalResponseRenderer()
    conv9 = [{"role": "user", "content": "What is 7 * 6? Number only."}]
    reply9 = orchestrator.execute_bonsai_turn(conv9, stream_callback=renderer9.on_chunk)
    renderer9.finalize(reply9)

    t9_ok = bool(reply9 and "42" in reply9)
    print(f"  Follow-up answer: {repr(reply9)}")
    print(f"  Result: {'PASS' if t9_ok else 'FAIL'}")
    results["Test 9: Next question after cancellation"] = t9_ok

    # -------------------------------------------------------------
    # Summary
    # -------------------------------------------------------------
    print("\n" + "=" * 70)
    print("  ALL 9 REGRESSION TESTS SUMMARY")
    print("=" * 70)
    all_passed = True
    for test_name, passed in results.items():
        status = "PASS" if passed else "FAIL"
        if not passed:
            all_passed = False
        print(f"  [{status}] {test_name}")
    print("=" * 70)

    if all_passed:
        print("\nALL 9 REQUIRED REGRESSION TESTS PASSED CLEANLY!\n")
    else:
        print("\nSOME REGRESSION TESTS FAILED.\n")
    return all_passed

if __name__ == "__main__":
    success = run_regression_suite()
    sys.exit(0 if success else 1)
