"""Controlled, GPU-locked local inference probe for Qwen (Ollama) and Bonsai (llama-server).

Extends Documents/Codex/.../probe_inference.py with full Ollama nanosecond timing breakdown,
llama-server timing metrics, configurable context/KV/offload/reasoning flags, multi-task
comparative suites, and atomic GPU lock + resource guard enforcement.
"""
from __future__ import annotations

import argparse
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
from typing import Any, Dict, List, Optional
from urllib.error import URLError

import psutil

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.alpha_omega.gpu_guard import (  # noqa: E402
    LOGS_DIR,
    GpuLock,
    capture_resource_snapshot,
    check_launch_headroom,
    ensure_runtime_dirs,
    query_gpu_telemetry,
    terminate_process_tree,
)

BONSAI_ROOT = Path(r"C:\AI\Bonsai")
BONSAI_BIN = BONSAI_ROOT / "bin" / "cuda" / "llama-server.exe"
BONSAI_MODEL = BONSAI_ROOT / "models" / "bonsai2-gguf" / "27B" / "Ternary-Bonsai-2-27B-PQ2_0.gguf"

QUICK_CASES = [
    {
        "id": "arith_42",
        "category": "factual",
        "prompt": "Return only the number equal to six times seven.",
        "max_tokens": 16,
        "check": "exact_42",
    }
]

COMPARE_CASES = [
    {
        "id": "factual_42",
        "category": "factual",
        "prompt": "Return only the number equal to six times seven.",
        "max_tokens": 32,
        "check": "contains_42",
    },
    {
        "id": "json_extract",
        "category": "structured_output",
        "prompt": (
            "Extract name, role, and year as strictly valid JSON with keys "
            'name, role, year from: "Ada Lovelace served as lead analyst in 1843." '
            "Return JSON only."
        ),
        "max_tokens": 96,
        "check": "valid_json_ada",
    },
    {
        "id": "coding_palindrome",
        "category": "coding",
        "prompt": "Write a concise Python function `is_even(n: int) -> bool` returning True iff n is even. Code only.",
        "max_tokens": 96,
        "check": "python_is_even",
    },
    {
        "id": "reasoning_boxes",
        "category": "reasoning",
        "prompt": (
            "A bat and a ball cost $1.10 total. The bat costs $1.00 more than the ball. "
            "How many cents does the ball cost? Give the final answer in cents."
        ),
        "max_tokens": 192,
        "check": "contains_5",
    },
    {
        "id": "tool_call_json",
        "category": "tool_call",
        "prompt": (
            'Available tool: get_weather(city: str). User asks: "Weather in Tokyo?" '
            'Reply ONLY with JSON: {"tool": "get_weather", "arguments": {"city": "Tokyo"}}'
        ),
        "max_tokens": 96,
        "check": "tool_tokyo",
    },
]


def _check_answer(check_id: str, text: str) -> bool:
    clean = (text or "").strip()
    if check_id == "exact_42":
        return clean == "42"
    if check_id == "contains_42":
        return "42" in clean
    if check_id == "valid_json_ada":
        start = clean.find("{")
        end = clean.rfind("}")
        if start == -1 or end <= start:
            return False
        try:
            obj = json.loads(clean[start : end + 1])
            return "Ada" in str(obj.get("name", "")) and str(obj.get("year")) == "1843"
        except Exception:
            return False
    if check_id == "python_is_even":
        return "def is_even" in clean and "% 2 == 0" in clean.replace(" ", "").replace("%2==0", "% 2 == 0") or (
            "def is_even" in clean and "%2==0" in clean.replace(" ", "")
        )
    if check_id == "contains_5":
        low = clean.lower()
        return "5 cent" in low or "$0.05" in low or clean.endswith("5") or "is 5" in low
    if check_id == "tool_tokyo":
        start = clean.find("{")
        end = clean.rfind("}")
        if start == -1 or end <= start:
            return False
        try:
            obj = json.loads(clean[start : end + 1])
            return obj.get("tool") == "get_weather" and "tokyo" in str(obj.get("arguments", {})).lower()
        except Exception:
            return False
    return bool(clean)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _ollama_tps(count: Optional[int], ns: Optional[int]) -> Optional[float]:
    if not count or not ns or ns <= 0:
        return None
    return round(float(count) / float(ns) * 1e9, 3)


def main() -> int:
    parser = argparse.ArgumentParser(description="Alpha Omega controlled inference probe")
    parser.add_argument("provider", choices=["qwen", "bonsai"])
    parser.add_argument("--model", default="qwen3.5:9b", help="Ollama model name (for qwen)")
    parser.add_argument("--layers", type=int, default=99, help="GPU layers (-ngl / num_gpu)")
    parser.add_argument("--ctx", type=int, default=2048, help="Context size")
    parser.add_argument("--threads", type=int, default=6, help="CPU threads")
    parser.add_argument("--batch", type=int, default=512, help="llama-server batch size")
    parser.add_argument("--ubatch", type=int, default=256, help="llama-server ubatch size")
    parser.add_argument("--flash-attn", choices=["on", "off", "auto"], default="on")
    parser.add_argument("--cache-type-k", default="", help="KV cache type K for llama-server (e.g. q8_0)")
    parser.add_argument("--cache-type-v", default="", help="KV cache type V for llama-server (e.g. q8_0)")
    parser.add_argument("--reasoning", choices=["on", "off"], default="off")
    parser.add_argument("--suite", choices=["quick", "compare"], default="quick")
    parser.add_argument("--runs", type=int, default=3, help="Runs for quick suite")
    parser.add_argument("--min-ram-gib", type=float, default=4.0)
    parser.add_argument("--planned-vram-mib", type=int, default=500)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()

    ensure_runtime_dirs()
    qwen = args.provider == "qwen"
    port = _find_free_port()
    base = f"http://127.0.0.1:{port}"
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    if qwen:
        ollama_bin = shutil.which("ollama") or r"C:\Users\Akshay aravind .rv\AppData\Local\Programs\Ollama\ollama.exe"
        cmd = [ollama_bin, "serve"]
        env = dict(
            os.environ,
            OLLAMA_HOST=base,
            OLLAMA_NOPRUNE="true",
            OLLAMA_NO_CLOUD="1",
            OLLAMA_NUM_PARALLEL="1",
            OLLAMA_MAX_LOADED_MODELS="1",
        )
    else:
        cmd = [
            str(BONSAI_BIN),
            "-m",
            str(BONSAI_MODEL),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "-ngl",
            str(args.layers),
            "-c",
            str(args.ctx),
            "-np",
            "1",
            "-t",
            str(args.threads),
            "-b",
            str(args.batch),
            "-ub",
            str(args.ubatch),
            "-fa",
            args.flash_attn,
            "--jinja",
            "--reasoning",
            args.reasoning,
        ]
        if args.cache_type_k:
            cmd.extend(["-ctk", args.cache_type_k])
        if args.cache_type_v:
            cmd.extend(["-ctv", args.cache_type_v])
        env = dict(os.environ)

    cases = QUICK_CASES * args.runs if args.suite == "quick" else COMPARE_CASES
    log_path = LOGS_DIR / f"probe_{args.provider}_{int(time.time())}.log"

    with GpuLock(label=f"probe_{args.provider}"):
        baseline_snap = check_launch_headroom(
            min_ram_gib=args.min_ram_gib,
            planned_gpu_mib=args.planned_vram_mib,
            headroom_mib=500,
        )
        print(json.dumps({"event": "baseline", "args": vars(args), "port": port, "snapshot": baseline_snap}), flush=True)

        samples: List[Dict[str, Any]] = []
        stop_evt = threading.Event()
        with open(log_path, "wb") as log_file:
            t_start = time.monotonic()
            proc = subprocess.Popen(cmd, env=env, stdout=log_file, stderr=log_file)
            owner = psutil.Process(proc.pid)

            def _sampler() -> None:
                while not stop_evt.is_set():
                    g = query_gpu_telemetry()
                    samples.append({
                        "used_mib": g.get("used_mib"),
                        "temp_c": g.get("temp_c"),
                        "ram_avail_gib": round(psutil.virtual_memory().available / (1024 ** 3), 3),
                    })
                    stop_evt.wait(1.0)

            sampler_thread = threading.Thread(target=_sampler, daemon=True)
            sampler_thread.start()
            try:
                while True:
                    if proc.poll() is not None or (time.monotonic() - t_start) > 120:
                        raise RuntimeError(f"Server readiness failed (rc={proc.poll()}, log={log_path})")
                    try:
                        with client.open(base + ("/api/version" if qwen else "/health"), timeout=2) as r:
                            data = json.load(r)
                        if data.get("version") or data.get("status") == "ok":
                            break
                    except (URLError, TimeoutError, OSError):
                        pass
                    time.sleep(0.4)

                ready_s = round(time.monotonic() - t_start, 3)
                print(json.dumps({"event": "ready", "ready_s": ready_s, "pid": proc.pid, "log": str(log_path)}), flush=True)

                for idx, case in enumerate(cases, start=1):
                    if qwen:
                        body = {
                            "model": args.model,
                            "messages": [{"role": "user", "content": case["prompt"]}],
                            "stream": True,
                            "think": args.reasoning == "on",
                            "options": {
                                "num_ctx": args.ctx,
                                "num_predict": case["max_tokens"],
                                **({"num_gpu": args.layers} if args.layers >= 0 else {}),
                                "num_thread": args.threads,
                                "temperature": 0,
                                "seed": 42,
                            },
                        }
                        url = base + "/api/chat"
                    else:
                        body = {
                            "messages": [{"role": "user", "content": case["prompt"]}],
                            "stream": True,
                            "max_tokens": case["max_tokens"],
                            "temperature": 0,
                            "seed": 42,
                            "chat_template_kwargs": {"enable_thinking": args.reasoning == "on"},
                        }
                        url = base + "/v1/chat/completions"

                    req = urllib.request.Request(
                        url,
                        data=json.dumps(body).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                    )
                    t_req = time.monotonic()
                    first_visible_s: Optional[float] = None
                    first_any_s: Optional[float] = None
                    content_parts: List[str] = []
                    reasoning_parts: List[str] = []
                    last_obj: Dict[str, Any] = {}

                    with client.open(req, timeout=args.timeout) as resp:
                        for raw in resp:
                            line = raw.decode("utf-8", errors="replace").strip().removeprefix("data: ").strip()
                            if not line or line == "[DONE]":
                                continue
                            obj = json.loads(line)
                            last_obj = obj
                            if obj.get("error"):
                                raise RuntimeError(f"Provider error: {obj['error']}")
                            if qwen:
                                msg = obj.get("message") or {}
                                piece = msg.get("content") or ""
                                r_piece = msg.get("thinking") or ""
                            else:
                                choices = obj.get("choices") or []
                                delta = choices[0].get("delta", {}) if choices else {}
                                piece = delta.get("content") or ""
                                r_piece = delta.get("reasoning_content") or ""
                            if (piece or r_piece) and first_any_s is None:
                                first_any_s = round(time.monotonic() - t_req, 3)
                            if r_piece:
                                reasoning_parts.append(r_piece)
                            if piece:
                                if first_visible_s is None:
                                    first_visible_s = round(time.monotonic() - t_req, 3)
                                content_parts.append(piece)

                    total_s = round(time.monotonic() - t_req, 3)
                    answer = "".join(content_parts).strip()
                    reasoning = "".join(reasoning_parts).strip()

                    record: Dict[str, Any] = {
                        "event": "run",
                        "run": idx,
                        "case_id": case["id"],
                        "category": case["category"],
                        "ttft_visible_s": first_visible_s,
                        "ttft_any_s": first_any_s,
                        "total_s": total_s,
                        "correct": _check_answer(case["check"], answer or reasoning),
                        "answer_preview": answer[:120],
                        "reasoning_chars": len(reasoning),
                    }
                    if qwen:
                        load_ns = last_obj.get("load_duration")
                        pe_cnt = last_obj.get("prompt_eval_count")
                        pe_ns = last_obj.get("prompt_eval_duration")
                        ev_cnt = last_obj.get("eval_count")
                        ev_ns = last_obj.get("eval_duration")
                        tot_ns = last_obj.get("total_duration")
                        record.update({
                            "load_ms": round(load_ns / 1e6, 2) if load_ns else None,
                            "prompt_eval_count": pe_cnt,
                            "prompt_eval_ms": round(pe_ns / 1e6, 2) if pe_ns else None,
                            "prompt_tps": _ollama_tps(pe_cnt, pe_ns),
                            "eval_count": ev_cnt,
                            "eval_ms": round(ev_ns / 1e6, 2) if ev_ns else None,
                            "generation_tps": _ollama_tps(ev_cnt, ev_ns),
                            "total_ms": round(tot_ns / 1e6, 2) if tot_ns else None,
                        })
                    else:
                        timings = last_obj.get("timings") or {}
                        record.update({
                            "prompt_n": timings.get("prompt_n"),
                            "prompt_ms": timings.get("prompt_ms"),
                            "prompt_tps": round(timings["prompt_per_second"], 3) if timings.get("prompt_per_second") else None,
                            "eval_count": timings.get("predicted_n"),
                            "eval_ms": timings.get("predicted_ms"),
                            "generation_tps": round(timings["predicted_per_second"], 3) if timings.get("predicted_per_second") else None,
                            "cache_n": timings.get("cache_n"),
                        })
                    print(json.dumps(record), flush=True)
            finally:
                stop_evt.set()
                sampler_thread.join(timeout=5)
                terminate_process_tree(owner.pid, timeout_s=5)
                valid_vram = [s["used_mib"] for s in samples if s.get("used_mib") is not None]
                valid_ram = [s["ram_avail_gib"] for s in samples if s.get("ram_avail_gib") is not None]
                print(json.dumps({
                    "event": "summary",
                    "samples": len(samples),
                    "peak_gpu_used_mib": max(valid_vram) if valid_vram else None,
                    "min_ram_available_gib": min(valid_ram) if valid_ram else None,
                }), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
