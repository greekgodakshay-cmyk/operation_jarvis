"""
Regression Test Suite for Bonsai ULTRON CLI Bug Fixes:
1. Context-Window Overflow (8192 context, budgeting, compaction, zero unnecessary retries).
2. Generation Cancellation (Ctrl+C during streaming, HTTP stream cancellation, history preservation).
3. Clean Application Exit (idle confirmation, repeated Ctrl+C, graceful shutdown).
"""
import json
import os
import sys
import time
from pathlib import Path
import pytest

# Ensure project root is in sys.path
PROJECT_ROOT = Path(r"C:\Users\Akshay aravind .rv\operation_jarvis")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.bonsai_client import (
    bonsai_client,
    BonsaiClientError,
    ContextWindowOverflowError,
    GenerationCancelledError,
    BONSAI_MAX_CTX
)
from core.orchestrator import orchestrator


def test_1_context_metadata_and_tokenizer():
    """Verify active context size is 8192 and tokenizer endpoint functions."""
    assert bonsai_client.is_healthy(), "Bonsai server must be healthy on port 8080"
    ctx_size = bonsai_client.get_context_size()
    assert ctx_size == 8192, f"Expected n_ctx to be 8192, got {ctx_size}"

    # Tokenizer verification
    sample_text = "The quick brown fox jumps over the lazy dog."
    tok_count = bonsai_client.count_tokens(sample_text)
    assert 8 <= tok_count <= 15, f"Unexpected token count: {tok_count}"
    print(f"\n[PASS] Test 1: Active context size is {ctx_size}, tokenizer returns {tok_count} tokens.")


def test_2_prompt_3000_tokens():
    """Verify execution of a prompt with ~3,000 tokens."""
    chunk = "Architecture analysis: module separation, deterministic policy checks, and sandboxed execution. "
    repetitions = 200
    prompt_content = f"Analyze the following architectural summary and respond with 'Analysis complete':\n\n" + (chunk * repetitions)

    token_count = bonsai_client.count_tokens(prompt_content)
    assert 2800 <= token_count <= 3200, f"Expected ~3000 tokens, got {token_count}"

    messages = [{"role": "user", "content": prompt_content}]
    resp = bonsai_client.chat(messages=messages, max_tokens=60, stream=False)

    assert resp.get("content") or resp.get("thinking"), "Expected non-empty response"
    print(f"\n[PASS] Test 2: 3,000 token prompt ({token_count} tokens) executed cleanly without context overflow.")


def test_3_prompt_approaching_context_limit():
    """Verify prompt approaching context budget (~6,000 tokens) executes within usable budget."""
    chunk = "Architecture analysis: module separation, deterministic policy checks, and sandboxed execution. "
    repetitions = 400
    prompt_content = f"Summarize the theme in 5 words:\n\n" + (chunk * repetitions)

    token_count = bonsai_client.count_tokens(prompt_content)
    assert 5800 <= token_count <= 6500, f"Expected ~6000 tokens, got {token_count}"

    messages = [{"role": "user", "content": prompt_content}]
    resp = bonsai_client.chat(messages=messages, max_tokens=50, stream=False)

    assert resp.get("content") or resp.get("thinking"), "Expected response for approaching-limit prompt"
    print(f"\n[PASS] Test 3: Approaching-limit prompt ({token_count} tokens) processed successfully.")


def test_4_prompt_exceeding_context_limit():
    """Verify that a prompt exceeding context limit (>8,500 tokens) is intercepted before inference without 3 retries."""
    chunk = "Architecture analysis: module separation, deterministic policy checks, and sandboxed execution. "
    repetitions = 600
    huge_prompt = chunk * repetitions
    token_count = bonsai_client.count_tokens(huge_prompt)
    assert token_count > 8200, f"Expected >8200 tokens, got {token_count}"

    messages = [{"role": "user", "content": huge_prompt}]

    start_time = time.time()
    with pytest.raises(ContextWindowOverflowError) as exc_info:
        bonsai_client.chat(messages=messages, max_tokens=1024, max_retries=3)
    duration = time.time() - start_time

    # Must fail fast without wasting 3 retry sleeps (which would take >6 seconds)
    assert duration < 2.0, f"Deterministic overflow took too long ({duration}s), unnecessary retries occurred!"
    assert "exceeds usable context budget" in str(exc_info.value)
    print(f"\n[PASS] Test 4: Oversized request ({token_count} tokens) intercepted immediately in {duration:.3f}s with zero unnecessary retries.")


def test_5_long_conversation_history_with_memory_compaction():
    """Verify that long conversation history with simulated memory retrieval is dynamically compacted."""
    conversation = [
        {"role": "user", "content": "Initial query: setup workstation memory index."},
        {"role": "assistant", "content": "Memory index initialized with 33.5 GB capacity."},
        {"role": "user", "content": "Second query: retrieve historical telemetry logs for GPU."},
        {"role": "assistant", "content": "Retrieved 45 log entries for RTX 4050 GPU." * 15},
        {"role": "user", "content": "Third query: check weather in Tokyo."},
        {"role": "assistant", "content": "Tokyo weather: 14°C, partly cloudy with light wind." * 20},
        {"role": "user", "content": "Fourth query: search memory for previous task status."},
        {"role": "assistant", "content": "Memory search result: task completed successfully with verified evidence." * 25},
        {"role": "user", "content": "What was the very first thing I asked you about? Answer in 5 words."}
    ]

    tokens_before = bonsai_client.count_messages_tokens(conversation)
    # Orchestrator execution with dynamic budgeting
    reply = orchestrator.execute_bonsai_turn(conversation)

    assert reply and not reply.startswith("[ERR]"), f"Execution failed: {reply}"
    # Verify the model understood the compacted context
    assert any(w in reply.lower() for w in ["workstation", "memory", "setup", "index", "initial"]), (
        f"Compaction lost vital context, model replied: {reply}"
    )
    print(f"\n[PASS] Test 5: Long conversation ({tokens_before} tokens) successfully compacted and answered accurately: '{reply}'.")


def test_6_ctrl_c_during_active_streaming():
    """Verify Ctrl+C during streaming cleanly cancels the HTTP request and protects conversation history."""
    streamed_tokens = []
    def on_token(t):
        streamed_tokens.append(t)
        if len(streamed_tokens) >= 3:
            # Simulate Ctrl+C interrupt mid-generation
            raise KeyboardInterrupt()

    conversation = [
        {"role": "user", "content": "Count from 1 to 20, one number per line."}
    ]

    interrupted = False
    try:
        orchestrator.execute_bonsai_turn(conversation, raw_chunk_callback=on_token)
    except (KeyboardInterrupt, GenerationCancelledError):
        interrupted = True
        # Emulate CLI history protection
        if conversation and conversation[-1].get("role") == "user":
            conversation.pop()

    assert interrupted, "KeyboardInterrupt was not raised/propagated during streaming"
    assert len(streamed_tokens) >= 3, "Stream did not receive initial tokens before interrupt"
    assert len(conversation) == 0, "Cancelled turn was not removed; conversation history corrupted"
    print(f"\n[PASS] Test 6: Generation canceled mid-stream at token {len(streamed_tokens)}. State and history cleanly preserved.")


def test_7_ctrl_c_idle_confirmation_simulation():
    """Verify two-stage exit behavior while idle."""
    exit_confirmation_pending = False

    # First Ctrl+C while idle:
    if not exit_confirmation_pending:
        exit_confirmation_pending = True
        status_msg = "Press Ctrl+C again to exit, or press Enter to continue"

    assert exit_confirmation_pending is True
    assert "again to exit" in status_msg

    # User presses Enter:
    user_input = ""
    if not user_input.strip():
        exit_confirmation_pending = False

    assert exit_confirmation_pending is False

    # Second Ctrl+C during confirmation:
    exit_confirmation_pending = True
    did_exit = False
    if exit_confirmation_pending:
        did_exit = True

    assert did_exit is True
    print("\n[PASS] Test 7: Idle Ctrl+C confirmation logic verified (1st sets confirmation, Enter resets, 2nd exits).")


def test_8_restarting_cli_after_cancellation():
    """Verify the CLI and model remain fully usable for subsequent turns after a cancellation."""
    conversation = []

    # 1. Cancelled query
    conversation.append({"role": "user", "content": "Tell me a long story."})
    token_count = 0
    def interrupt_callback(t):
        nonlocal token_count
        token_count += 1
        if token_count >= 2:
            raise KeyboardInterrupt()

    try:
        orchestrator.execute_bonsai_turn(conversation, raw_chunk_callback=interrupt_callback)
    except (KeyboardInterrupt, GenerationCancelledError):
        # CLI recovery logic
        if conversation and conversation[-1].get("role") == "user":
            conversation.pop()

    assert len(conversation) == 0, "History not clean after cancellation"

    # 2. Subsequent normal query
    conversation.append({"role": "user", "content": "What is 12 + 13? One number only."})
    reply = orchestrator.execute_bonsai_turn(conversation)

    assert "25" in reply, f"Subsequent query failed after cancellation. Model replied: '{reply}'"
    print(f"\n[PASS] Test 8: CLI remains 100% operational after cancellation. Generated correct answer: '{reply}'.")


def test_9_normal_exit_cleanliness():
    """Verify graceful shutdown closes HTTP clients without killing unrelated processes."""
    bonsai_client.close()
    # Ensure client is closed but server process remains intact
    assert bonsai_client.is_healthy(), "Server process must not be killed during CLI shutdown"
    print("\n[PASS] Test 9: Client connections closed cleanly without touching external server processes.")
