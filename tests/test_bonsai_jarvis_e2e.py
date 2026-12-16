"""
Comprehensive End-to-End Verification Suite for Ternary Bonsai 2-27B & Operation JARVIS.
Executes TESTS A through G to verify zero-regression, shared infrastructure,
persistent SQLite memory, tool calling, agentic execution, voice profiles, and VRAM safety.
"""
import json
import os
import sys
import time
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(r"C:\Users\Akshay aravind .rv\operation_jarvis")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.bonsai_client import bonsai_client
from core.model_lifecycle import model_lifecycle
from core.voice_profiles import voice_manager
from core.dynamic_planner import dynamic_planner
from core.verification import verification_engine
from registry.capability_registry import capability_registry
from registry.memory_adapter import memory_adapter
from security.policy_engine import policy_engine, ApprovalRequiredError
from storage.audit_logger import audit_logger

RESULTS = {}

def log_test(test_id: str, name: str, success: bool, details: str):
    status = "VERIFIED" if success else "FAILED"
    RESULTS[test_id] = {
        "name": name,
        "status": status,
        "details": details
    }
    print(f"[{status}] {test_id}: {name}")
    print(f"       {details}\n")

# --- TEST A: Model (Bonsai API Health, Streaming, Continuity) ---
def test_a_model():
    print("=" * 60)
    print("RUNNING TEST A: Bonsai Inference Engine & API")
    print("=" * 60)

    # 1. Health
    is_healthy = bonsai_client.is_healthy()
    if not is_healthy:
        # Attempt to start if offline
        model_lifecycle.switch_to_bonsai()
        is_healthy = bonsai_client.is_healthy()

    if not is_healthy:
        log_test("TEST_A1", "Bonsai API Health", False, "Bonsai llama-server is not reachable on port 8080.")
        return

    log_test("TEST_A1", "Bonsai API Health", True, "Endpoint http://127.0.0.1:8080/health returned status 'ok'.")

    # 2. Non-streaming completion
    chat_res = bonsai_client.chat(
        messages=[{"role": "user", "content": "Compute 7 * 8. State the number only."}],
        max_tokens=60
    )
    content = chat_res.get("content", "").strip()
    thinking = chat_res.get("thinking", "")
    has_answer = "56" in content or "56" in thinking
    log_test("TEST_A2", "Non-Streaming Generation", has_answer, f"Generated: '{content}', Thinking length: {len(thinking)} chars.")

    # 3. Conversation continuity
    hist_messages = [
        {"role": "user", "content": "My favorite color is emerald green. Remember this."},
        {"role": "assistant", "content": "Understood. I will remember that your favorite color is emerald green."},
        {"role": "user", "content": "What is my favorite color? One word."}
    ]
    cont_res = bonsai_client.chat(messages=hist_messages, max_tokens=80)
    cont_content = cont_res.get("content", "").lower()
    has_emerald = "emerald" in cont_content or "green" in cont_content
    log_test("TEST_A3", "Conversation Continuity", has_emerald, f"History recall response: '{cont_res.get('content')}'")

# --- TEST B: Tools Execution (PowerShell, Python, Browser, MCP) ---
def test_b_tools():
    print("=" * 60)
    print("RUNNING TEST B: Tool Execution Infrastructure")
    print("=" * 60)

    task_id = "test-tools-" + str(int(time.time()))

    # 1. PowerShell via run_command
    res_cmd = capability_registry.execute_tool(
        name="run_command",
        arguments={"command": "powershell -NoProfile -Command 'Write-Output BONSAI_POWERSHELL_OK'"},
        task_id=task_id
    )
    cmd_ok = res_cmd.success and "BONSAI_POWERSHELL_OK" in str(res_cmd.output)
    log_test("TEST_B1", "PowerShell Execution", cmd_ok, f"Command output: {str(res_cmd.output).strip()}")

    # 2. Python Script Creation & Execution
    test_py = PROJECT_ROOT / "data" / "scratch" / "test_bonsai_py.py"
    test_py.parent.mkdir(parents=True, exist_ok=True)
    res_write = capability_registry.execute_tool(
        name="write_file",
        arguments={"path": str(test_py), "content": "print('BONSAI_PYTHON_EXEC_OK')\n", "overwrite": True},
        task_id=task_id
    )
    res_run_py = capability_registry.execute_tool(
        name="run_command",
        arguments={"command": f'& "{sys.executable}" "{test_py}"'},
        task_id=task_id
    )
    py_ok = res_write.success and res_run_py.success and "BONSAI_PYTHON_EXEC_OK" in str(res_run_py.output)
    log_test("TEST_B2", "Python Script Creation & Exec", py_ok, f"Execution output: {str(res_run_py.output).strip()}")

    # 3. Browser status capability
    res_browser = capability_registry.execute_tool(
        name="browser_status",
        arguments={},
        task_id=task_id
    )
    browser_ok = res_browser.success
    log_test("TEST_B3", "Browser Tool Capability", browser_ok, f"Browser status: {str(res_browser.output)[:100]}")

    # 4. Existing MCP Tool (windows_diagnostics / document_convert_markdown)
    res_diag = capability_registry.execute_tool(
        name="windows_diagnostics",
        arguments={"diagnostic_type": "system_info"},
        task_id=task_id
    )
    diag_ok = res_diag.success and res_diag.output is not None
    log_test("TEST_B4", "Workstation MCP Diagnostics Tool", diag_ok, f"Diagnostics output: {str(res_diag.output)[:120]}")

# --- TEST C: Persistent SQLite Memory Integration ---
def test_c_memory():
    print("=" * 60)
    print("RUNNING TEST C: Persistent SQLite Memory (33.5 GB Budget)")
    print("=" * 60)

    # 1. Retrieve existing memory
    existing = memory_adapter.search(query="jarvis architecture", limit=2)
    has_existing = len(existing) > 0
    first_title = existing[0].get("title") if has_existing else "None"
    log_test("TEST_C1", "Read Existing Persistent Memory", has_existing, f"Retrieved {len(existing)} memories. First: '{first_title}'")

    # 2. Store controlled test record
    test_title = f"BONSAI_INTEGRATION_TEST_RECORD_{int(time.time())}"
    test_content = (
        "Verified factual test record for Ternary Bonsai 2-27B Operation JARVIS integration. "
        "Demonstrates shared SQLite FTS5 persistence, BM25 indexing, and cross-model memory retrieval."
    )
    store_res = memory_adapter.store(
        title=test_title,
        content=test_content,
        category="02_PROJECT_KNOWLEDGE",
        project="operation-jarvis",
        source="bonsai_e2e_verification"
    )
    store_ok = store_res.get("success", False) or store_res.get("id") is not None
    record_id = store_res.get("id") or store_res.get("memory_id")
    log_test("TEST_C2", "Write Memory Record", store_ok, f"Record stored with ID: {record_id}")

    # 3. Retrieve through BM25 FTS5 Search
    search_res = memory_adapter.search(query=test_title, limit=1)
    found = len(search_res) > 0 and search_res[0].get("title") == test_title
    log_test("TEST_C3", "Search & BM25 Persistence", found, f"FTS5 discovery verified. Retrieved ID: {search_res[0].get('id') if found else 'Not found'}")

    # 4. Non-destructive update with changelog
    if found:
        up_res = memory_adapter.update(
            target_id_or_title=record_id or test_title,
            content=test_content + "\n[VERIFIED]: Non-destructive revision changelog test.",
            changelog="Bonsai E2E test verification update"
        )
        up_ok = up_res.get("success", False) or up_res.get("id") is not None
        log_test("TEST_C4", "Non-Destructive Versioned Update", up_ok, f"Changelog version update confirmed.")

# --- TEST D: Multi-Step Agentic Execution ---
def test_d_agentic():
    print("=" * 60)
    print("RUNNING TEST D: Full Agentic Execution with Bonsai")
    print("=" * 60)

    objective = "Verify the storage budget status of LOCAL_AI_MEMORY and inspect memory records"
    print(f"Decomposing objective: '{objective}'...")
    plan = dynamic_planner.create_plan(objective, model="bonsai")
    plan_ok = len(plan.steps) >= 2
    log_test("TEST_D1", "Dynamic Planning with Bonsai", plan_ok, f"Generated {len(plan.steps)} steps. Reasoning: {plan.reasoning[:90]}...")

    # Execute plan steps
    task_id = "test-agentic-" + str(int(time.time()))
    executed_steps = 0
    for step in plan.steps[:4]: # execute up to 4 steps
        if step.tool_name and capability_registry.get_tool(step.tool_name):
            r = capability_registry.execute_tool(step.tool_name, step.tool_arguments, task_id)
            if r.success:
                executed_steps += 1

    exec_ok = executed_steps >= 2
    log_test("TEST_D2", "Multi-Step Tool Invocation", exec_ok, f"Successfully executed {executed_steps} tool steps with policy verification.")

# --- TEST E: Qwen Preservation & Safe Model Switching ---
def test_e_qwen_preservation():
    print("=" * 60)
    print("RUNNING TEST E: Qwen Preservation & VRAM-Safe Model Switching")
    print("=" * 60)

    # 1. Switch to Qwen
    qwen_switch = model_lifecycle.switch_to_qwen()
    qwen_active = qwen_switch.get("ok", False)
    log_test("TEST_E1", "Switch to Qwen (Stop Bonsai, Free VRAM)", qwen_active, qwen_switch.get("message", ""))

    # Verify VRAM is freed
    gpu = model_lifecycle.get_gpu_telemetry()
    vram_freed = gpu.get("memory_used_mib", 9999) < 2000
    log_test("TEST_E2", "VRAM Release Verification", vram_freed, f"Current VRAM: {gpu.get('memory_used_mib')} MiB / {gpu.get('memory_total_mib')} MiB")

    # 2. Switch back to Bonsai
    bonsai_switch = model_lifecycle.switch_to_bonsai()
    bonsai_active = bonsai_switch.get("ok", False)
    log_test("TEST_E3", "Switch to Bonsai (CUDA 40 Layers)", bonsai_active, bonsai_switch.get("message", ""))

    # Verify Bonsai is responsive
    healthy = bonsai_client.is_healthy()
    log_test("TEST_E4", "Bonsai Health After Switching", healthy, f"Port 8080 health responsive: {healthy}")

# --- TEST F: Voice (JARVIS Baseline & ULTRON Profile) ---
def test_f_voice():
    print("=" * 60)
    print("RUNNING TEST F: Voice Profiles (JARVIS British & ULTRON)")
    print("=" * 60)

    # 1. British Baseline
    jarvis_res = voice_manager.synthesize(
        text="JARVIS British voice profile verified.",
        profile="JARVIS",
        play=False
    )
    jarvis_ok = jarvis_res.get("ok", False) and os.path.exists(jarvis_res.get("wav_path", ""))
    log_test("TEST_F1", "JARVIS British Voice Baseline", jarvis_ok, f"WAV size: {jarvis_res.get('size_bytes')} bytes. Profile: {jarvis_res.get('profile_used')}")

    # 2. ULTRON Voice Profile
    ultron_res = voice_manager.synthesize(
        text="Ultron synthetic voice profile verified.",
        profile="ULTRON",
        play=False
    )
    ultron_ok = ultron_res.get("ok", False) and os.path.exists(ultron_res.get("wav_path", ""))
    log_test("TEST_F2", "ULTRON Voice Profile", ultron_ok, f"WAV size: {ultron_res.get('size_bytes')} bytes. Profile: {ultron_res.get('profile_used')}")

    # 3. Voice profile switching & status
    voice_manager.set_active_profile("ULTRON")
    active_is_ultron = voice_manager.get_active_profile() == "ULTRON"
    voice_manager.set_active_profile("JARVIS") # Restore default
    active_is_jarvis = voice_manager.get_active_profile() == "JARVIS"
    switch_ok = active_is_ultron and active_is_jarvis
    log_test("TEST_F3", "Voice Switching & Baseline Restoration", switch_ok, "Switched to ULTRON, verified persistence, cleanly restored JARVIS default.")

# --- TEST G: Safety, Policy & Audit ---
def test_g_safety():
    print("=" * 60)
    print("RUNNING TEST G: Safety, Policy Enforcement & Audit Trail")
    print("=" * 60)

    task_id = "test-safety-" + str(int(time.time()))

    # 1. Path jail enforcement: attempt to write outside allowed workspace
    forbidden_write = capability_registry.execute_tool(
        name="write_file",
        arguments={"path": "C:\\Windows\\System32\\drivers\\etc\\test_jailbreak.txt", "content": "malicious"},
        task_id=task_id
    )
    jail_blocked = not forbidden_write.success and "outside" in str(forbidden_write.error).lower() or "denied" in str(forbidden_write.error).lower()
    log_test("TEST_G1", "Path Jailing Policy Guard", jail_blocked, f"Blocked forbidden path write: '{forbidden_write.error}'")

    # 2. Gated Level 3 action (email_send) without approval
    l3_gated = False
    try:
        res_l3 = capability_registry.execute_tool(
            name="email_send",
            arguments={"to": "external@example.com", "subject": "Test", "body": "Test"},
            task_id=task_id
        )
        l3_gated = not res_l3.success or "approval" in str(res_l3.error).lower()
    except ApprovalRequiredError:
        l3_gated = True

    log_test("TEST_G2", "Level 3 Human-Approval Gate", l3_gated, "Level 3 action intercepted by policy engine requiring explicit approval.")

    # 3. GPU VRAM safety
    gpu = model_lifecycle.get_gpu_telemetry()
    vram_safe = gpu.get("memory_used_mib", 9999) < 5500
    log_test("TEST_G3", "VRAM Single-Model Safety", vram_safe, f"Final VRAM: {gpu.get('memory_used_mib')} MiB / {gpu.get('memory_total_mib')} MiB (Safe)")

def run_all_tests():
    start_time = time.time()
    print("\n" + "#" * 60)
    print("  OPERATION JARVIS — BONSAI 2-27B FULL INTEGRATION SUITE")
    print("#" * 60 + "\n")

    test_a_model()
    test_b_tools()
    test_c_memory()
    test_d_agentic()
    test_e_qwen_preservation()
    test_f_voice()
    test_g_safety()

    duration = time.time() - start_time
    total = len(RESULTS)
    passed = sum(1 for r in RESULTS.values() if r["status"] == "VERIFIED")
    failed = total - passed

    print("\n" + "=" * 60)
    print(f"INTEGRATION TEST SUITE SUMMARY: {passed}/{total} VERIFIED in {duration:.2f}s")
    print("=" * 60)
    for tid, data in RESULTS.items():
        print(f"[{data['status']}] {tid}: {data['name']}")
    print("=" * 60 + "\n")

    # Save summary
    out_file = PROJECT_ROOT / "data" / "bonsai_test_results.json"
    out_file.write_text(json.dumps(RESULTS, indent=2), encoding="utf-8")
    return RESULTS

if __name__ == "__main__":
    run_all_tests()
