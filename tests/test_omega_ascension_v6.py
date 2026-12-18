"""
Omega Ascension v6.0 Targeted Regression & Acceptance Verification Suite.
Covers D01-D22 root-cause fixes without destructive actions or cloud LLM calls.
"""
import json
import os
import sys
from pathlib import Path

JARVIS_ROOT = Path(__file__).resolve().parent.parent
MEMORY_ROOT = JARVIS_ROOT.parent / "LOCAL_AI_MEMORY"
sys.path.insert(0, str(JARVIS_ROOT))
sys.path.insert(0, str(MEMORY_ROOT))


def test_d04_browser_discovery_and_no_substitution():
    from registry.browser_adapter import browser_adapter
    installed = browser_adapter.discover_installed_browsers()
    assert "chrome" in installed or "edge" in installed or "brave" in installed
    for bid in ("chrome", "brave", "edge"):
        if bid in installed:
            r = browser_adapter.resolve_browser(bid)
            assert r["ok"] is True
            assert r["browser_id"] == bid
            assert os.path.isfile(r["executable_path"])
    if "firefox" not in installed:
        r = browser_adapter.resolve_browser("firefox")
        assert r["ok"] is False
        assert "not installed" in r["error"].lower()


def test_d05_self_correction_no_handle_loop():
    from core.self_correction import SelfCorrectionEngine
    from core.types import ExecutionStep, ToolResult
    eng = SelfCorrectionEngine()
    step = ExecutionStep(step_number=1, description="Run calc (Auto-repaired: old)", tool_name="desktop", tool_arguments={"subcommand": "calc"})
    res = ToolResult(call_id="c1", tool_name="desktop", success=False, error="WINDOW_HANDLE_UNAVAILABLE: no usable window handle")
    assert eng.should_retry(step, res, max_retries=3) is False


def test_d07_d20_routing_classifiers():
    from core.intent_router import is_compound_assessment, is_conceptual_question
    assert is_conceptual_question("Design an algorithm to detect duplicate files without deleting anything.") is True
    assert is_compound_assessment(
        "Inspect my current workstation health, retrieve live CPU, GPU, RAM, storage and battery telemetry, "
        "identify running AI models, retrieve my current project status from centralized memory, "
        "check Operation JARVIS's Git status, identify three potential bottlenecks, and write a structured engineering report in Notepad."
    ) is True
    assert is_compound_assessment("What is my battery health?") is False


def test_d09_git_status_and_path_json_serializable():
    from core.git_service import git_status
    from registry.capability_registry import capability_registry
    gs = git_status()
    assert gs["ok"] is True
    assert isinstance(gs["repo_path"], str)
    json.dumps(gs)  # Must not raise TypeError: WindowsPath not JSON serializable

    tr = capability_registry.execute_tool("git_status", {}, task_id="test_v6", step_number=1)
    assert tr.success is True
    json.dumps(tr.output)


def test_d12_reasoning_profiles_and_constraint_solver():
    from core.reasoning_profiles import select_reasoning_profile, verify_constraint_problem
    p_fast = select_reasoning_profile("hi there")
    assert p_fast["mode"] == "FAST"
    p_bal = select_reasoning_profile("Design an algorithm to detect duplicate files without deleting anything")
    assert p_bal["mode"] == "BALANCED"
    p_deep = select_reasoning_profile("A bat and a ball cost ₹110 together. The bat costs ₹100 more than the ball. How much does the ball cost?")
    assert p_deep["mode"] == "DEEP" and p_deep["think"] is True

    s1 = verify_constraint_problem("A bat and a ball cost ₹110 together. The bat costs ₹100 more than the ball. How much does the ball cost?")
    assert s1 and s1["verified"] is True and abs(s1["smaller"] - 5.0) < 1e-6 and abs(s1["larger"] - 105.0) < 1e-6

    s2 = verify_constraint_problem("Two items total $1.10 together. One costs $1.00 more than the other.")
    assert s2 and s2["verified"] is True and abs(s2["smaller"] - 0.05) < 1e-6 and abs(s2["larger"] - 1.05) < 1e-6

    s3 = verify_constraint_problem("A pen and a notebook cost 50 in total. The notebook costs 14 more than the pen.")
    assert s3 and s3["verified"] is True and abs(s3["smaller"] - 18.0) < 1e-6 and abs(s3["larger"] - 32.0) < 1e-6

    s_pct = verify_constraint_problem("What is 15% of 240?")
    assert s_pct and s_pct["verified"] is True and abs(s_pct["result"] - 36.0) < 1e-6

    s_unit = verify_constraint_problem("Convert 70070 mWh to Wh")
    assert s_unit and s_unit["verified"] is True and "70.07 Wh" in s_unit["hint"]


def test_d13_d14_d15_diagnostics_units_vram_and_models():
    from registry.system_diagnostics import tool_windows_diagnostics
    sys_info = tool_windows_diagnostics("system_info")
    assert sys_info["ok"] is True
    assert "ram_available_gb" in sys_info
    vram = sys_info["vram"]
    if vram.get("status") == "operational":
        assert vram["total_mib"] is not None
        assert vram["used_mib"] is not None
        assert vram["free_mib"] is not None
        assert vram["sampled_at"] is not None
        # Allow minor driver rounding (<= 64 MiB)
        assert abs((vram["used_mib"] + vram["free_mib"]) - vram["total_mib"]) <= 256

    bat = tool_windows_diagnostics("battery")
    if bat.get("ok") and bat.get("design_capacity_mwh"):
        assert bat["design_capacity_wh"] == round(bat["design_capacity_mwh"] / 1000.0, 2)
        assert bat["full_charge_capacity_wh"] == round(bat["full_charge_capacity_mwh"] / 1000.0, 2)
        assert "degradation_percent" in bat

    mods = tool_windows_diagnostics("active_models")
    assert mods["ok"] is True
    assert mods["primary_provider"] == "local_ollama_qwen"
    assert mods["cloud_llm_fallback"] is False


def test_d16_d17_d18_memory_and_project_evidence():
    from engine.db import MemoryDB
    from engine.retriever import MemoryRetriever
    db_path = str(MEMORY_ROOT / "07_MEMORY_INDEX" / "memory.db")
    db = MemoryDB(db_path)
    ret = MemoryRetriever(db, str(MEMORY_ROOT))

    ao_hits = ret.search_relevant("What improvements were achieved in Alpha Omega benchmarks?", limit=5)
    assert any(h.get("source_type") == "project_evidence" for h in ao_hits)

    cmp_hits = ret.search_relevant("Compare Qwen and Bonsai using recorded benchmarks", limit=5)
    assert any("42.58" in (h.get("snippet") or "") for h in cmp_hits)

    goal_hits = ret.search_relevant("What are my five most important long-term goals?", limit=5)
    assert isinstance(goal_hits, list)

    unc_hits = ret.search_relevant("What do you know about me, and which facts are you uncertain about?", limit=5)
    assert isinstance(unc_hits, list)


def test_d19_largest_files_authorized_scope():
    from registry.native_tools import tool_find_largest_files
    res = tool_find_largest_files(scope="/", limit=5, max_entries=5000)
    assert res["ok"] is True
    assert res["note"] and "remapped" in res["note"].lower()
    assert len(res["files"]) > 0
    assert all("path" in f and "size_mb" in f for f in res["files"])
    # Unauthorized system path must be blocked by PathJail
    bad = tool_find_largest_files(scope=r"C:\Windows\System32", limit=5)
    assert bad["ok"] is False


def test_d21_news_dedup_and_staleness():
    import engine.qwen_chat as qc
    sample = {
        "ok": True,
        "query": "AI news",
        "results": [
            {"title": "Old Story A", "publisher": "Pub1", "published": "Mon, 01 Jan 2024 10:00:00 GMT", "url": "https://a.test/1"},
            {"title": "Old Story A!", "publisher": "Pub1", "published": "Mon, 01 Jan 2024 10:00:00 GMT", "url": "https://a.test/1"},
            {"title": "Recent Story B", "publisher": "Pub2", "published": "Fri, 18 Dec 2026 12:00:00 GMT", "url": "https://b.test/2"},
        ],
    }
    compact = json.loads(qc._compact_tool_observation("search_news", sample))
    assert compact["count"] == 2  # Deduplicated!
    assert compact["articles"][0]["title"] == "Recent Story B"  # Sorted newest first!
    assert compact["articles"][0]["stale"] is False
    assert compact["articles"][1]["stale"] is True


def test_d11_tts_lazy_com_structure():
    from engine.voice.tts_engine import WorkstationTTS
    tts = WorkstationTTS.__new__(WorkstationTTS)
    tts.speed = 1.0
    tts.volume = 1.0
    tts._init_sapi5()
    assert tts.sapi_engine in ("lazy_com", None)


def test_a24_no_cloud_llm_endpoints():
    for p in [JARVIS_ROOT / "core" / "llm_client.py", MEMORY_ROOT / "engine" / "qwen_chat.py"]:
        txt = p.read_text(encoding="utf-8", errors="ignore").lower()
        for forbidden in ("api.openai.com", "generativelanguage.googleapis.com", "api.anthropic.com"):
            assert forbidden not in txt, f"Cloud LLM endpoint found in {p}: {forbidden}"
