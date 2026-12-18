"""Controlled Qwen Q1-Q10 workload matrix (2048/4096/8192, think off/on, and tool-token measurement)."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List
from urllib.error import URLError

import psutil

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from registry.capability_registry import capability_registry
from registry.memory_adapter import memory_adapter
from tools.alpha_omega.gpu_guard import (
    LOGS_DIR,
    GpuLock,
    check_launch_headroom,
    ensure_runtime_dirs,
    query_gpu_telemetry,
    terminate_process_tree,
)

CASES: List[Dict[str, Any]] = [
    {"id": "Q1_factual", "ctx": 2048, "think": False, "max_tokens": 24, "prompt": "Return only the number equal to six times seven.", "check": lambda s: "42" in s},
    {"id": "Q2_explain", "ctx": 2048, "think": False, "max_tokens": 180, "prompt": "Explain SQLite WAL mode in 4 concise bullet points.", "check": lambda s: "wal" in s.lower() and len(s.split()) >= 25},
    {"id": "Q3_json", "ctx": 2048, "think": False, "max_tokens": 96, "prompt": 'Extract JSON with keys name, role, year from: "Ada Lovelace served as lead analyst in 1843." Return JSON only.', "check": lambda s: "ada" in s.lower() and "1843" in s},
    {"id": "Q4_coding", "ctx": 4096, "think": False, "max_tokens": 128, "prompt": "Write Python `def merge_two(a: list[int], b: list[int]) -> list[int]:` returning sorted union without duplicates. Code only.", "check": lambda s: "def merge_two" in s and "sorted" in s},
    {"id": "Q5_debug", "ctx": 4096, "think": False, "max_tokens": 160, "prompt": "What bug is in `def avg(xs): return sum(xs)/len(xs)` when xs is empty, and how do you fix it? Answer concisely.", "check": lambda s: "empty" in s.lower() or "zero" in s.lower()},
    {"id": "Q6_memory", "ctx": 2048, "think": False, "max_tokens": 96, "prompt": None, "check": lambda s: "jarvis" in s.lower()},
    {"id": "Q7_tool_select", "ctx": 2048, "think": False, "max_tokens": 80, "prompt": 'Tools: get_weather(city), read_file(path). User: "Weather in Tokyo?" Reply ONLY JSON {"tool":..., "arguments":...}.', "check": lambda s: "get_weather" in s and "tokyo" in s.lower()},
    {"id": "Q8_tool_exec", "ctx": 2048, "think": False, "max_tokens": 80, "prompt": None, "check": lambda s: "jarvis" in s.lower() and any(w in s.lower() for w in ("runtime", "agent", "system", "local", "assistant", "framework"))},
    {"id": "Q9_multiturn_think_on", "ctx": 4096, "think": True, "max_tokens": 512, "messages": [
        {"role": "user", "content": "Remember variable X = 17."},
        {"role": "assistant", "content": "Understood, X = 17."},
        {"role": "user", "content": "Compute X * 3 + 5. Reply with the final integer."},
    ], "check": lambda s: "56" in s},
    {"id": "Q10_long_ctx_8192", "ctx": 8192, "think": False, "max_tokens": 64, "prompt": ("Module log line: status nominal, subsystem verified.\n" * 180) + "\nCODE_TOKEN: ZETA-918.\nWhat is CODE_TOKEN? Reply with the token only.", "check": lambda s: "ZETA-918" in s},
]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _run_chat(client, base: str, payload: Dict[str, Any], timeout: int = 120) -> Dict[str, Any]:
    req = urllib.request.Request(base + "/api/chat", json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"})
    t0 = time.monotonic()
    ttft = None
    content = []
    thinking = []
    last = {}
    with client.open(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            obj = json.loads(line)
            last = obj
            msg = obj.get("message") or {}
            c = msg.get("content") or ""
            th = msg.get("thinking") or ""
            if th:
                thinking.append(th)
            if c:
                if ttft is None:
                    ttft = round(time.monotonic() - t0, 3)
                content.append(c)
    total_s = round(time.monotonic() - t0, 3)
    pe = last.get("prompt_eval_count") or 0
    pe_ns = last.get("prompt_eval_duration") or 0
    ev = last.get("eval_count") or 0
    ev_ns = last.get("eval_duration") or 0
    ld_ns = last.get("load_duration") or 0
    return {
        "content": "".join(content).strip(),
        "thinking_chars": len("".join(thinking)),
        "ttft_s": ttft,
        "total_s": total_s,
        "load_ms": round(ld_ns / 1e6, 2) if ld_ns else None,
        "prompt_tokens": pe,
        "prompt_tps": round(pe / pe_ns * 1e9, 2) if pe_ns > 0 else None,
        "completion_tokens": ev,
        "generation_tps": round(ev / ev_ns * 1e9, 2) if ev_ns > 0 else None,
    }


def main() -> int:
    ensure_runtime_dirs()
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    ollama_bin = shutil.which("ollama") or r"C:\Users\Akshay aravind .rv\AppData\Local\Programs\Ollama\ollama.exe"
    env = dict(os.environ, OLLAMA_HOST=base, OLLAMA_NOPRUNE="true", OLLAMA_NO_CLOUD="1", OLLAMA_NUM_PARALLEL="1", OLLAMA_MAX_LOADED_MODELS="1")
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    log_path = LOGS_DIR / f"qwen_matrix_{int(time.time())}.log"

    # Build Q6 memory prompt and Q8 authorized tool execution context
    mem = memory_adapter.retrieve_within_budget("Operation JARVIS", max_tokens=250, limit=2)
    CASES[5]["prompt"] = f"Using ONLY this memory snippet, state what project it describes in 1 sentence:\n{mem['context_text']}"
    tool_count = len(capability_registry.list_tools())
    read_res = capability_registry.execute_tool("read_file", {"path": "README.md"}, task_id="q8_matrix", step_number=1)
    raw_content = read_res.output.get("content", str(read_res.output)) if isinstance(read_res.output, dict) else str(read_res.output)
    snippet = str(raw_content)[:400]
    CASES[7]["prompt"] = f"Tool `read_file` returned ({tool_count} registered tools total):\n{snippet}\nSummarize in one sentence what this file introduces."

    with GpuLock(label="qwen_matrix"):
        check_launch_headroom(min_ram_gib=4.0, planned_gpu_mib=500, headroom_mib=500)
        samples = []
        stop_evt = threading.Event()
        with open(log_path, "wb") as lf:
            proc = subprocess.Popen([ollama_bin, "serve"], env=env, stdout=lf, stderr=lf)
            owner = psutil.Process(proc.pid)

            def _samp():
                while not stop_evt.is_set():
                    g = query_gpu_telemetry()
                    samples.append((g.get("used_mib"), psutil.virtual_memory().available / (1024 ** 3)))
                    stop_evt.wait(1.0)

            st = threading.Thread(target=_samp, daemon=True)
            st.start()
            try:
                t0 = time.monotonic()
                while True:
                    if proc.poll() is not None or time.monotonic() - t0 > 60:
                        raise RuntimeError("Ollama failed to start")
                    try:
                        with client.open(base + "/api/version", timeout=2) as r:
                            if json.load(r).get("version"):
                                break
                    except (URLError, TimeoutError, OSError):
                        pass
                    time.sleep(0.3)

                results = []
                for case in CASES:
                    msgs = case.get("messages") or [{"role": "user", "content": case["prompt"]}]
                    payload = {
                        "model": "qwen3.5:9b",
                        "messages": msgs,
                        "stream": True,
                        "think": case["think"],
                        "options": {"num_ctx": case["ctx"], "num_predict": case["max_tokens"], "num_gpu": 99, "num_thread": 6, "temperature": 0, "seed": 42},
                    }
                    r = _run_chat(client, base, payload)
                    ok = bool(case["check"](r["content"]))
                    results.append({
                        "id": case["id"],
                        "ctx": case["ctx"],
                        "think": case["think"],
                        "correct": ok,
                        **{k: v for k, v in r.items() if k != "content"},
                        "preview": r["content"][:100],
                    })

                # Measure exact runtime prompt_eval_count for tool-schema token reduction (93 vs 10 vs 8)
                all_tools = capability_registry.list_tool_definitions_for_llm()
                top10 = capability_registry.find_relevant_tools("Check git status and read README.md", limit=10)
                top8 = capability_registry.find_relevant_tools("Check git status and read README.md", limit=8)
                tok_counts = {}
                for label, tlist in (("all_93", all_tools), ("top_10", top10), ("top_8", top8)):
                    p = {
                        "model": "qwen3.5:9b",
                        "messages": [{"role": "user", "content": "Check git status and read README.md"}],
                        "tools": tlist,
                        "stream": True,
                        "think": False,
                        "options": {"num_ctx": 8192 if label == "all_93" else 2048, "num_predict": 1, "num_gpu": 99, "temperature": 0},
                    }
                    res_t = _run_chat(client, base, p)
                    tok_counts[label] = {
                        "tool_count": len(tlist),
                        "schema_chars": len(json.dumps(tlist)),
                        "runtime_prompt_tokens": res_t["prompt_tokens"],
                    }
            finally:
                stop_evt.set()
                st.join(timeout=4)
                terminate_process_tree(owner.pid, timeout_s=5)

    valid_v = [v for v, _ in samples if v is not None]
    valid_r = [r for _, r in samples if r is not None]
    report = {
        "cases": results,
        "tool_token_comparison": tok_counts,
        "peak_gpu_used_mib": max(valid_v) if valid_v else None,
        "min_ram_available_gib": round(min(valid_r), 3) if valid_r else None,
        "log": str(log_path),
    }
    out_path = REPO_ROOT / "docs" / "alpha_omega" / "evidence" / "qwen_matrix.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({
        "passed": sum(1 for x in results if x["correct"]),
        "total": len(results),
        "tool_tokens": tok_counts,
        "peak_vram": report["peak_gpu_used_mib"],
        "min_ram_gib": report["min_ram_available_gib"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
