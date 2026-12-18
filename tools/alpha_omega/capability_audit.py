"""Capability inventory, overlap/conflict audit, and skill-routing benchmark."""
from __future__ import annotations

import json
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from registry.capability_registry import capability_registry
from registry.skill_adapter import skill_registry


def main() -> int:
    tools = capability_registry.list_tools()
    skills = skill_registry.list_skills()

    # Check skill name collisions / plugin overlap
    base_names = defaultdict(list)
    for s in skills:
        base = s["name"].split(":", 1)[-1]
        base_names[base].append({"full_name": s["name"], "plugin": s["source_plugin"], "path": s["path"]})
    skill_overlaps = {k: v for k, v in base_names.items() if len(v) > 1}

    # Benchmark skill lookup (preserving omega_alpha_bench.json methodology)
    prompts = [
        "summarize a document",
        "review code security",
        "search local files",
        "build an accessible React UI",
        "debug failing unit test",
    ]
    samples_us = []
    rankings = {}
    for q in prompts:
        rankings[q] = [s.name for s in skill_registry.find_relevant_skills(q, max_count=3)]
    for _ in range(9):
        t0 = time.perf_counter_ns()
        for _ in range(200):
            for q in prompts:
                skill_registry.find_relevant_skills(q, max_count=3)
        dt_ns = time.perf_counter_ns() - t0
        samples_us.append(round((dt_ns / 1000.0) / (200 * len(prompts)), 2))

    # Measure capability tool selection latency & context reduction
    t_tool_0 = time.perf_counter_ns()
    for _ in range(100):
        rel = capability_registry.find_relevant_tools("check git status and read README.md", limit=8)
    tool_lookup_us = round(((time.perf_counter_ns() - t_tool_0) / 1000.0) / 100, 2)
    full_chars = len(json.dumps(capability_registry.list_tool_definitions_for_llm()))
    sel_chars = len(json.dumps(rel))

    # Read mcp_config.json safely (no env values)
    mcp_cfg_path = Path(r"C:\Users\Akshay aravind .rv\.gemini\config\mcp_config.json")
    mcp_servers = {}
    if mcp_cfg_path.exists():
        raw_mcp = json.loads(mcp_cfg_path.read_text(encoding="utf-8")).get("mcpServers", {})
        for k, v in raw_mcp.items():
            mcp_servers[k] = {
                "command": v.get("command"),
                "serverUrl": v.get("serverUrl"),
                "transport": "remote_http" if v.get("serverUrl") else "stdio",
                "disabled": v.get("disabled", False),
                "broken_command": v.get("command") is None and v.get("serverUrl") is None,
            }

    report = {
        "tool_count": len(tools),
        "skill_count": len(skills),
        "skills_by_plugin": skill_registry.count_by_source(),
        "skill_name_overlaps": skill_overlaps,
        "skill_lookup_us": {
            "min": min(samples_us),
            "median": statistics.median(samples_us),
            "max": max(samples_us),
            "sample_rankings": rankings,
        },
        "tool_disclosure": {
            "lookup_us": tool_lookup_us,
            "full_schema_chars": full_chars,
            "selective_8_chars": sel_chars,
            "context_reduction_pct": round((1 - sel_chars / full_chars) * 100, 2),
        },
        "mcp_servers": mcp_servers,
    }
    out_path = REPO_ROOT / "docs" / "alpha_omega" / "evidence" / "capability_inventory.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({
        "tool_count": report["tool_count"],
        "skill_count": report["skill_count"],
        "overlap_count": len(skill_overlaps),
        "skill_median_us": report["skill_lookup_us"]["median"],
        "tool_lookup_us": tool_lookup_us,
        "tool_ctx_reduction_pct": report["tool_disclosure"]["context_reduction_pct"],
        "mcp_broken": [k for k, v in mcp_servers.items() if v["broken_command"]],
        "saved": str(out_path),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
