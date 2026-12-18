"""
Bonsai 2-27B Client for Operation JARVIS.
Provides high-performance OpenAI-compatible connectivity to the local PrismML llama.cpp
runtime on port 8080 (Ternary-Bonsai-2-27B-PQ2_0.gguf).
Supports native function calling, real streaming, structured JSON, reasoning tag extraction,
prompt token counting, deterministic error detection, and context-window budget management.
"""
import json
import logging
import os
import re
import time
import uuid
from typing import Any, Dict, List, Optional
import httpx

logger = logging.getLogger("jarvis.bonsai")

BONSAI_DEFAULT_BASE_URL = "http://127.0.0.1:8080/v1"
BONSAI_DEFAULT_MODEL = "bonsai"
BONSAI_MAX_CTX = 8192

class BonsaiClientError(Exception):
    pass

class ContextWindowOverflowError(BonsaiClientError):
    """Raised when a request exceeds the usable or available context window budget."""
    pass

class GenerationCancelledError(BonsaiClientError):
    """Raised when generation is aborted or cancelled by user interrupt."""
    pass

class BonsaiClient:
    def __init__(self, base_url: Optional[str] = None, timeout: float = 300.0):
        self.base_url = (base_url or os.getenv("BONSAI_API_URL", BONSAI_DEFAULT_BASE_URL)).rstrip("/")
        self.health_url = self.base_url.replace("/v1", "") + "/health"
        self.props_url = self.base_url.replace("/v1", "") + "/props"
        self.tokenize_url = self.base_url.replace("/v1", "") + "/tokenize"
        self.timeout = httpx.Timeout(timeout=timeout, connect=15.0)
        self.client = httpx.Client(base_url=self.base_url, timeout=self.timeout)
        self._cached_ctx: Optional[int] = None
        self._cached_ctx_time: float = 0.0

    def is_healthy(self) -> bool:
        """Checks if Bonsai llama-server is healthy and ready to accept requests."""
        try:
            r = httpx.get(self.health_url, timeout=2.0)
            return r.status_code == 200 and r.json().get("status") == "ok"
        except Exception:
            return False

    def close(self):
        """Safely closes HTTP client sessions."""
        try:
            self.client.close()
        except Exception:
            pass

    def get_server_metadata(self) -> Dict[str, Any]:
        """Retrieves model and context metadata from llama-server."""
        try:
            r = self.client.get("/models", timeout=3.0)
            if r.status_code == 200:
                data = r.json()
                models = data.get("data", []) or data.get("models", [])
                if models:
                    return models[0]
            return {}
        except Exception as e:
            logger.debug(f"Could not retrieve server metadata: {e}")
            return {}

    def get_context_size(self) -> int:
        """
        Dynamically retrieves the configured n_ctx context size from the active llama-server.
        Caches the result for 30 seconds; falls back to BONSAI_MAX_CTX (8192).
        """
        now = time.time()
        if self._cached_ctx and (now - self._cached_ctx_time < 30.0):
            return self._cached_ctx

        try:
            r = httpx.get(self.props_url, timeout=2.0)
            if r.status_code == 200:
                data = r.json()
                n_ctx = data.get("default_generation_settings", {}).get("n_ctx")
                if n_ctx and isinstance(n_ctx, int) and n_ctx > 0:
                    self._cached_ctx = n_ctx
                    self._cached_ctx_time = now
                    return n_ctx
        except Exception as e:
            logger.debug(f"Could not fetch server props for n_ctx: {e}")

        return BONSAI_MAX_CTX

    def count_tokens(self, text: str) -> int:
        """
        Estimates or counts tokens using the actual llama-server /tokenize endpoint.
        Falls back to a conservative character-based ratio (~3.2 chars/token).
        """
        if not text:
            return 0
        try:
            r = httpx.post(self.tokenize_url, json={"content": text}, timeout=3.0)
            if r.status_code == 200:
                tokens = r.json().get("tokens", [])
                if isinstance(tokens, list):
                    return len(tokens)
        except Exception:
            pass
        return max(1, int(len(text) / 3.2))

    def count_messages_tokens(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None
    ) -> int:
        """
        Counts the total prompt tokens across system prompt, messages, and tool definitions.
        """
        parts = []
        if tools:
            parts.append(json.dumps(tools))
        for m in messages:
            role = m.get("role", "user")
            content = m.get("content") or ""
            parts.append(f"<|im_start|>{role}\n{content}<|im_end|>")
            if "tool_calls" in m:
                parts.append(json.dumps(m["tool_calls"]))
        joined = "\n".join(parts)
        return self.count_tokens(joined)

    def extract_clean_content(self, text: str) -> str:
        """Strips internal reasoning / <think> tags while preserving answers."""
        if not text:
            return ""
        clean = text.strip()
        if "<think>" in clean and "</think>" in clean:
            clean = re.sub(r"<think>.*?</think>", "", clean, flags=re.DOTALL).strip()
        elif "<think>" in clean:
            clean = clean.split("<think>", 1)[-1].strip()
        clean = clean.replace("</think>", "").replace("<think>", "").strip()
        return clean

    def extract_json(self, text: str) -> Dict[str, Any]:
        """Extracts JSON object from markdown code fences, plan patterns, or raw string."""
        clean = self.extract_clean_content(text)
        fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", clean, flags=re.DOTALL)
        if fence_match:
            try:
                return json.loads(fence_match.group(1))
            except json.JSONDecodeError:
                pass

        plan_match = re.search(r'(\{\s*"(?:reasoning|steps)".*\})', clean, flags=re.DOTALL)
        if plan_match:
            try:
                return json.loads(plan_match.group(1))
            except json.JSONDecodeError:
                pass

        last_brace = clean.rfind("}")
        if last_brace != -1:
            for j in range(len(clean)):
                if clean[j] == "{":
                    candidate = clean[j:last_brace + 1]
                    for suffix in ("", "\n]}", "\n]}}", "}"):
                        try:
                            p = json.loads(candidate + suffix)
                            if isinstance(p, dict) and "steps" in p and isinstance(p["steps"], list) and len(p["steps"]) > 0:
                                return p
                        except Exception:
                            continue

            has_plan_markers = '"steps"' in clean or '"reasoning"' in clean
            if not has_plan_markers:
                for j in range(len(clean)):
                    if clean[j] == "{":
                        candidate = clean[j:last_brace + 1]
                        try:
                            p = json.loads(candidate)
                            if isinstance(p, dict) and len(p) > 0:
                                return p
                        except Exception:
                            continue

        brace_match = re.search(r"(\{.*\})", clean, flags=re.DOTALL)
        if brace_match:
            try:
                return json.loads(brace_match.group(1))
            except json.JSONDecodeError:
                pass
        raise BonsaiClientError(f"Failed to parse valid JSON from Bonsai output:\n{clean}")

    def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: str = "auto",
        format_json: bool = False,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        stream: bool = False,
        stream_callback: Optional[Any] = None,
        max_retries: int = 3,
        raw_chunk_callback: Optional[Any] = None,
        think: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """
        Executes chat completion against Bonsai server with budget verification,
        real streaming token yield, interrupt propagation, and deterministic error handling.
        """
        if not self.is_healthy():
            raise BonsaiClientError(
                "Bonsai server is not responding on port 8080. "
                "Ensure Bonsai inference server is active via 'jarvis-model bonsai' or 'bonsai'."
            )
        if self.client.is_closed:
            self.client = httpx.Client(base_url=self.base_url, timeout=self.timeout)

        # 1. Context Window Budget Verification
        active_ctx = self.get_context_size()
        usable_budget = max(512, active_ctx - max_tokens - 64)
        prompt_tokens = self.count_messages_tokens(messages, tools)

        if prompt_tokens > usable_budget:
            raise ContextWindowOverflowError(
                f"Request ({prompt_tokens} tokens) exceeds usable context budget "
                f"({usable_budget} tokens) for context size ({active_ctx} tokens). "
                f"Compaction or pruning required before inference submission."
            )

        payload: Dict[str, Any] = {
            "model": BONSAI_DEFAULT_MODEL,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream
        }
        if think is not None:
            payload["chat_template_kwargs"] = {"enable_thinking": bool(think)}

        if format_json:
            payload["response_format"] = {"type": "json_object"}

        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice

        # 2. Execution: Streaming Path
        if stream:
            payload["stream"] = True
            for attempt in range(1, max_retries + 1):
                try:
                    start_time = time.time()
                    content_chunks = []
                    reasoning_chunks = []
                    streamed_tool_calls: List[Dict[str, Any]] = []

                    with self.client.stream("POST", "/chat/completions", json=payload) as resp:
                        if resp.status_code != 200:
                            err_body = resp.read().decode("utf-8", errors="replace")
                            if resp.status_code == 400 and (
                                "exceeds the available context size" in err_body or
                                "exceed_context_size_error" in err_body
                            ):
                                raise ContextWindowOverflowError(f"Bonsai returned HTTP 400: {err_body}")
                            raise BonsaiClientError(f"Bonsai returned HTTP {resp.status_code}: {err_body}")

                        in_think = False
                        for line in resp.iter_lines():
                            if not line:
                                continue
                            if line.startswith("data: "):
                                data_str = line[6:].strip()
                                if data_str == "[DONE]":
                                    break
                                try:
                                    chunk = json.loads(data_str)
                                    choices = chunk.get("choices", [])
                                    if choices:
                                        delta = choices[0].get("delta", {})
                                        d_content = delta.get("content") or ""
                                        d_reasoning = delta.get("reasoning_content") or ""
                                        if d_reasoning:
                                            reasoning_chunks.append(d_reasoning)
                                            if raw_chunk_callback:
                                                raw_chunk_callback(d_reasoning)
                                        if d_content:
                                            content_chunks.append(d_content)
                                            if raw_chunk_callback:
                                                raw_chunk_callback(d_content)
                                            if stream_callback:
                                                chunk_to_stream = d_content
                                                if "<think>" in chunk_to_stream:
                                                    in_think = True
                                                    chunk_to_stream = chunk_to_stream.split("<think>", 1)[0]
                                                if in_think:
                                                    if "</think>" in chunk_to_stream:
                                                        in_think = False
                                                        chunk_to_stream = chunk_to_stream.split("</think>", 1)[-1]
                                                    else:
                                                        chunk_to_stream = ""
                                                if chunk_to_stream:
                                                    stream_callback(chunk_to_stream)
                                        tc_deltas = delta.get("tool_calls", [])
                                        for tc_d in tc_deltas:
                                            idx = tc_d.get("index", 0)
                                            while len(streamed_tool_calls) <= idx:
                                                streamed_tool_calls.append({
                                                    "id": "",
                                                    "type": "function",
                                                    "function": {"name": "", "arguments": ""}
                                                })
                                            t_item = streamed_tool_calls[idx]
                                            if tc_d.get("id"):
                                                t_item["id"] = tc_d["id"]
                                            f_chunk = tc_d.get("function", {})
                                            if f_chunk.get("name"):
                                                t_item["function"]["name"] += f_chunk["name"]
                                            if f_chunk.get("arguments"):
                                                t_item["function"]["arguments"] += f_chunk["arguments"]
                                except json.JSONDecodeError:
                                    pass

                    duration = time.time() - start_time
                    full_content = "".join(content_chunks)
                    full_reasoning = "".join(reasoning_chunks)
                    clean_content = self.extract_clean_content(full_content)
                    if not clean_content and full_reasoning:
                        fence_m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", full_reasoning, flags=re.DOTALL)
                        if fence_m:
                            clean_content = fence_m.group(1).strip()
                        else:
                            clean_content = self.extract_clean_content(full_reasoning)

                    normalized_tool_calls = []
                    for stc in streamed_tool_calls:
                        f_info = stc.get("function", {})
                        fn_name = f_info.get("name", "")
                        fn_args = f_info.get("arguments", "{}")
                        if isinstance(fn_args, str):
                            try:
                                fn_args = json.loads(fn_args)
                            except Exception:
                                pass
                        if fn_name:
                            normalized_tool_calls.append({
                                "id": stc.get("id") or f"call-{uuid.uuid4().hex[:8]}",
                                "type": "function",
                                "function": {
                                    "name": fn_name,
                                    "arguments": fn_args
                                }
                            })

                    return {
                        "role": "assistant",
                        "content": clean_content,
                        "raw_content": full_content,
                        "thinking": full_reasoning,
                        "tool_calls": normalized_tool_calls,
                        "duration_seconds": round(duration, 3),
                        "prompt_eval_count": prompt_tokens,
                        "eval_count": len(content_chunks),
                        "model_used": "bonsai-2-27b",
                        "is_cloud": False,
                        "provider": "bonsai_local"
                    }
                except ContextWindowOverflowError:
                    # Deterministic error: do NOT retry
                    raise
                except KeyboardInterrupt:
                    logger.info("Generation cancelled by user via KeyboardInterrupt.")
                    raise GenerationCancelledError("Generation cancelled by user.")
                except Exception as e:
                    last_error = e
                    if attempt < max_retries:
                        time.sleep(1.0 * attempt)
            raise BonsaiClientError(f"Bonsai streaming chat failed after {max_retries} attempts: {last_error}")

        # 3. Execution: Non-Streaming Path
        last_error = None
        for attempt in range(1, max_retries + 1):
            try:
                start_time = time.time()
                resp = self.client.post("/chat/completions", json=payload)
                duration = time.time() - start_time

                if resp.status_code != 200:
                    err_text = resp.text
                    if resp.status_code == 400 and (
                        "exceeds the available context size" in err_text or
                        "exceed_context_size_error" in err_text
                    ):
                        logger.error(f"Deterministic context window overflow detected: {err_text}")
                        raise ContextWindowOverflowError(f"Bonsai returned HTTP 400: {err_text}")
                    raise BonsaiClientError(f"Bonsai returned HTTP {resp.status_code}: {err_text}")

                data = resp.json()
                choice = data.get("choices", [{}])[0]
                msg = choice.get("message", {})

                content = msg.get("content", "") or ""
                reasoning = msg.get("reasoning_content", "") or ""
                clean_content = self.extract_clean_content(content)
                if not clean_content and reasoning:
                    fence_m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", reasoning, flags=re.DOTALL)
                    if fence_m:
                        clean_content = fence_m.group(1).strip()
                    else:
                        plan_m = re.search(r'(\{\s*"(?:reasoning|steps)".*\})', reasoning, flags=re.DOTALL)
                        if plan_m:
                            clean_content = plan_m.group(1).strip()
                        else:
                            json_match = re.search(r"(\{.*\})", reasoning, flags=re.DOTALL)
                            if json_match:
                                clean_content = json_match.group(1).strip()
                            else:
                                clean_content = self.extract_clean_content(reasoning)

                # Normalize native tool calls
                raw_tool_calls = msg.get("tool_calls", [])
                normalized_tool_calls = []
                for tc in raw_tool_calls:
                    f_info = tc.get("function", {})
                    fn_name = f_info.get("name") or tc.get("name") or ""
                    fn_args = f_info.get("arguments") or tc.get("arguments") or {}
                    if isinstance(fn_args, str):
                        try:
                            fn_args = json.loads(fn_args)
                        except Exception:
                            pass
                    if fn_name:
                        normalized_tool_calls.append({
                            "id": tc.get("id", f"call-{uuid.uuid4().hex[:8]}"),
                            "type": "function",
                            "function": {
                                "name": fn_name,
                                "arguments": fn_args
                            }
                        })

                # Fallback: JSON tool call syntax inside content
                if not normalized_tool_calls and tools and "{" in content and "}" in content:
                    for t in tools:
                        t_name = t.get("function", {}).get("name", "")
                        if f'"{t_name}"' in content or f"'{t_name}'" in content:
                            try:
                                parsed = self.extract_json(content)
                                if parsed.get("name") == t_name or parsed.get("tool") == t_name:
                                    normalized_tool_calls.append({
                                        "id": f"call-{uuid.uuid4().hex[:8]}",
                                        "type": "function",
                                        "function": {
                                            "name": t_name,
                                            "arguments": parsed.get("arguments") or parsed.get("args") or parsed
                                        }
                                    })
                            except Exception:
                                pass

                usage = data.get("usage", {})
                p_tokens = usage.get("prompt_tokens", prompt_tokens)
                comp_tokens = usage.get("completion_tokens", 0)

                return {
                    "role": msg.get("role", "assistant"),
                    "content": clean_content,
                    "raw_content": content,
                    "thinking": reasoning,
                    "tool_calls": normalized_tool_calls,
                    "duration_seconds": round(duration, 3),
                    "prompt_eval_count": p_tokens,
                    "eval_count": comp_tokens,
                    "model_used": "bonsai-2-27b",
                    "is_cloud": False,
                    "provider": "bonsai_local"
                }
            except ContextWindowOverflowError:
                # Deterministic error: do NOT retry
                raise
            except KeyboardInterrupt:
                logger.info("Generation cancelled by user via KeyboardInterrupt.")
                raise GenerationCancelledError("Generation cancelled by user.")
            except Exception as e:
                last_error = e
                if attempt < max_retries:
                    time.sleep(1.0 * attempt)

        raise BonsaiClientError(f"Bonsai chat completion failed after {max_retries} attempts: {last_error}")

bonsai_client = BonsaiClient()
