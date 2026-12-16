"""
Unified Intent Classification & Action Routing Engine for Operation JARVIS.

Cleanly distinguishes conversational queries, memory lookups/writes, system diagnostics,
weather, verified Windows application control, desktop observation, multi-step workflows,
Bonsai deep reasoning, and emergency cancellation — routing each through policy-checked
capabilities with explicit task lifecycle states.
"""
import logging
import os
import re
import subprocess
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

from core.app_registry import app_registry
from core.desktop_controller import desktop_controller
from core.desktop_observer import observe_desktop
from core.llm_client import llm_client
from registry.memory_adapter import memory_adapter
from security.injection_guard import injection_guard
from security.policy_engine import policy_engine
from storage.audit_logger import audit_logger

logger = logging.getLogger("jarvis.intent_router")

STOP_PATTERNS = re.compile(
    r"^(?:jarvis\s+)?(?:stop|cancel|abort|halt|emergency\s+stop|shut\s+up|be\s+quiet)[.!?]*$",
    re.IGNORECASE,
)


def _clean_utterance(text: str) -> str:
    t = (text or "").strip()
    t = re.sub(r"^(?:hey\s+|ok(?:ay)?\s+)?jarvis[,:\s]+", "", t, flags=re.IGNORECASE).strip()
    return t


class IntentRouter:
    def route_and_execute(
        self,
        utterance: str,
        allow_desktop_observation: bool = True,
        model_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Executes a natural language command or question through the unified JARVIS orchestrator.
        Returns structured state transitions:
        Received -> Understood -> Planned -> Executing -> Verified / Failed / Cancelled.
        """
        t0 = time.time()
        raw = (utterance or "").strip()
        if not raw:
            return {
                "ok": False,
                "intent": "EMPTY",
                "task_state": "Failed",
                "reply": "I didn't catch that. Please try again.",
            }

        # Guard against indirect prompt injection inside user/external text
        if injection_guard.scan_for_injection(raw):
            audit_logger.log_event(
                task_id="intent_router",
                event_type="prompt_injection_blocked",
                details={"preview": raw[:120]},
            )
            return {
                "ok": False,
                "intent": "SECURITY_REJECTED",
                "task_state": "Cancelled",
                "reply": "Request rejected by JARVIS security policy due to unsafe override instructions.",
            }

        # 1. Emergency Stop / Cancellation
        if STOP_PATTERNS.match(raw):
            from registry.opensky_adapter import tool_opensky_stop
            tool_opensky_stop()
            return {
                "ok": True,
                "intent": "EMERGENCY_STOP",
                "task_state": "Cancelled",
                "stop_session": True,
                "reply": "Stopped. Active voice and desktop operations cancelled.",
            }

        if policy_engine.is_emergency_stopped():
            return {
                "ok": False,
                "intent": "BLOCKED_BY_EMERGENCY_STOP",
                "task_state": "Cancelled",
                "reply": "Emergency stop is active. Reset emergency stop before running commands.",
            }

        cleaned = _clean_utterance(raw)
        lower = cleaned.lower().rstrip(".!?")

        # 2. Active application query ("which application is currently active")
        if re.search(r"\b(?:which|what)\s+(?:app(?:lication)?|window|program)\s+is\s+(?:currently\s+)?(?:active|focused|in\s+focus)\b", lower):
            active = app_registry.get_active_window()
            if active.get("ok"):
                reply = f"The currently active application is {active.get('process_name')} with window title {active.get('window_title') or 'untitled'}."
            else:
                reply = "I could not identify an active foreground window."
            return {
                "ok": True,
                "intent": "APP_ACTIVE_QUERY",
                "task_state": "Verified",
                "action_result": active,
                "reply": reply,
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 3. Desktop observation ("look at my desktop and tell me which application is open")
        if re.search(r"\b(?:look\s+at|observe|inspect|check|see)\s+(?:my\s+)?(?:desktop|screen)\b", lower) or re.search(r"\bwhat(?:'s|\s+is)\s+on\s+(?:my\s+)?screen\b", lower):
            obs = observe_desktop(question=cleaned, allow_screenshot=allow_desktop_observation)
            if not obs.get("ok"):
                return {
                    "ok": False,
                    "intent": "DESKTOP_OBSERVE",
                    "task_state": "Failed",
                    "reply": obs.get("error", "Desktop observation failed."),
                }
            reply = obs.get("observation") or obs.get("summary") or "Desktop inspected."
            return {
                "ok": True,
                "intent": "DESKTOP_OBSERVE",
                "task_state": "Verified",
                "action_result": obs,
                "reply": reply,
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 4. Close last opened application ("close the application I just opened")
        if re.search(r"\bclose\s+(?:the\s+)?(?:app(?:lication)?|program|window)\s+(?:i\s+)?(?:just\s+)?opened\b", lower):
            res = app_registry.close_last_opened()
            return {
                "ok": res.get("ok", False),
                "intent": "APP_CLOSE_LAST",
                "task_state": "Verified" if res.get("ok") else "Failed",
                "action_result": res,
                "reply": res.get("message") or res.get("error") or "Could not close application.",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 5. Multi-step: Open File Explorer and navigate to folder
        m_explorer_folder = re.match(
            r"^(?:open|launch)\s+(?:file\s+explorer|explorer|files)\s+and\s+(?:navigate|go|open)\s+(?:to\s+)?(?:my\s+)?([a-z0-9 _-]+?)(?:\s+folder)?$",
            lower,
        )
        if m_explorer_folder:
            folder_name = m_explorer_folder.group(1).strip()
            folder_path = desktop_controller.resolve_folder(folder_name)
            if not folder_path or not folder_path.exists():
                return {
                    "ok": False,
                    "intent": "DESKTOP_MULTI_STEP",
                    "task_state": "Failed",
                    "reply": f"I could not find a folder named {folder_name}.",
                }
            subprocess.Popen(
                [r"C:\Windows\explorer.exe", str(folder_path)],
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                shell=False,
            )
            time.sleep(0.8)
            return {
                "ok": True,
                "intent": "DESKTOP_MULTI_STEP",
                "task_state": "Verified",
                "action_result": {"folder": str(folder_path), "app": "File Explorer"},
                "reply": f"Opened File Explorer to your {folder_path.name} folder.",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 6. Multi-step: Open Chrome and search for <query>
        m_chrome_search = re.match(
            r"^(?:open|launch)\s+(?:google\s+)?chrome\s+and\s+(?:search|look\s+up|google)\s+(?:for\s+)?(.+)$",
            lower,
        )
        if m_chrome_search:
            search_q = m_chrome_search.group(1).strip()
            chrome_app = app_registry.resolve_app("google chrome")
            if not chrome_app or not chrome_app.get("executable_path"):
                return {
                    "ok": False,
                    "intent": "DESKTOP_MULTI_STEP",
                    "task_state": "Failed",
                    "reply": "Google Chrome is not installed in the verified application registry.",
                }
            url = f"https://www.google.com/search?q={quote_plus(search_q)}"
            subprocess.Popen(
                [chrome_app["executable_path"], url],
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                shell=False,
            )
            time.sleep(1.0)
            return {
                "ok": True,
                "intent": "DESKTOP_MULTI_STEP",
                "task_state": "Verified",
                "action_result": {"app": "Google Chrome", "search_query": search_q, "url": url},
                "reply": f"Opened Google Chrome and searched for {search_q}.",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 7. Multi-step: Open <app> and <observe / tell me ...>
        m_open_observe = re.match(
            r"^(?:open|launch|start)\s+([a-z0-9 ._+-]+?)\s+and\s+(?:tell\s+me|check|see|observe|find\s+out|verify)\s+(.+)$",
            lower,
        )
        if m_open_observe:
            target_app = m_open_observe.group(1).strip()
            question_part = m_open_observe.group(2).strip()
            launch_res = app_registry.open_application(target_app)
            if not launch_res.get("ok"):
                return {
                    "ok": False,
                    "intent": "APP_OPEN_AND_OBSERVE",
                    "task_state": "Failed",
                    "action_result": launch_res,
                    "reply": launch_res.get("error") or f"Could not open {target_app}.",
                }
            # Allow GUI window brief settle time before observation
            time.sleep(2.5)
            obs = observe_desktop(
                question=f"I just opened {launch_res['app']}. Tell me: {question_part}",
                allow_screenshot=allow_desktop_observation,
            )
            reply = obs.get("observation") or launch_res.get("message")
            return {
                "ok": True,
                "intent": "APP_OPEN_AND_OBSERVE",
                "task_state": "Verified",
                "action_result": {"launch": launch_res, "observation": obs},
                "reply": reply,
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 8. Simple App Launch ("open chrome", "open spotify if installed", "open davinci resolve")
        m_open = re.match(r"^(?:open|launch|start)\s+(?:my\s+)?(.+?)(?:\s+if\s+installed)?$", lower)
        if m_open:
            target = m_open.group(1).strip()
            # Check if it's a known folder first (e.g. "open downloads")
            folder = desktop_controller.resolve_folder(target)
            if folder and folder.exists():
                subprocess.Popen(
                    [r"C:\Windows\explorer.exe", str(folder)],
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                    shell=False,
                )
                return {
                    "ok": True,
                    "intent": "FOLDER_OPEN",
                    "task_state": "Verified",
                    "action_result": {"folder": str(folder)},
                    "reply": f"Opened your {folder.name} folder.",
                    "duration_seconds": round(time.time() - t0, 2),
                }
            res = app_registry.open_application(target)
            if res.get("ok"):
                return {
                    "ok": True,
                    "intent": "APP_OPEN",
                    "task_state": "Verified",
                    "action_result": res,
                    "reply": res.get("message"),
                    "duration_seconds": round(time.time() - t0, 2),
                }
            return {
                "ok": False,
                "intent": "APP_OPEN",
                "task_state": "Failed" if res.get("status") != "NOT_REGISTERED" else "Awaiting approval",
                "action_result": res,
                "reply": res.get("error") or f"{target} is not installed or registered.",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 9. Switch / Focus Application ("switch to chrome", "focus vscode")
        m_switch = re.match(r"^(?:switch\s+to|focus|bring\s+up)\s+(.+)$", lower)
        if m_switch:
            target = m_switch.group(1).strip()
            res = app_registry.focus_application(target)
            return {
                "ok": res.get("ok", False),
                "intent": "APP_SWITCH",
                "task_state": "Verified" if res.get("ok") else "Failed",
                "action_result": res,
                "reply": res.get("message") or res.get("error"),
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 10. Close named Application ("close chrome", "close calculator")
        m_close = re.match(r"^(?:close|quit|exit)\s+(.+)$", lower)
        if m_close:
            target = m_close.group(1).strip()
            res = app_registry.close_application(target)
            return {
                "ok": res.get("ok", False),
                "intent": "APP_CLOSE",
                "task_state": "Verified" if res.get("ok") else "Failed",
                "action_result": res,
                "reply": res.get("message") or res.get("error"),
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 11. Weather information
        if re.search(r"\b(?:weather|temperature|forecast)\b", lower):
            from core.weather_service import get_weather
            w = get_weather()
            if w.get("ok"):
                reply = (
                    f"Weather in {w.get('location', 'your area')}: {w.get('condition', 'clear')}, "
                    f"{w.get('temperature_c', '--')} degrees Celsius, feels like {w.get('feels_like_c', '--')}."
                )
            else:
                reply = w.get("error") or "Live weather is currently unavailable."
            return {
                "ok": w.get("ok", False),
                "intent": "WEATHER_INFO",
                "task_state": "Verified" if w.get("ok") else "Failed",
                "action_result": w,
                "reply": reply,
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 12. System Diagnostics ("why is my laptop running slowly?")
        if re.search(r"\b(?:running\s+slowly|slow\s+laptop|cpu\s+usage|ram\s+usage|vram|gpu\s+usage|system\s+diagnostics)\b", lower):
            from registry.system_diagnostics import tool_windows_diagnostics
            from core.model_lifecycle import ModelLifecycleController
            diag = tool_windows_diagnostics(diagnostic_type="system_info")
            gpu = ModelLifecycleController().get_gpu_telemetry()
            mem_pct = diag.get("ram_percent") or diag.get("memory_percent") or "unknown"
            cpu_pct = diag.get("cpu_percent") or "unknown"
            summary_prompt = (
                f"User asked: {cleaned}\n"
                f"Live telemetry: CPU {cpu_pct}%, RAM {mem_pct}%, "
                f"GPU VRAM {gpu.get('memory_used_mib')}/{gpu.get('memory_total_mib')} MiB, "
                f"Extra telemetry: {str(diag)[:400]}\n"
                "Explain concisely in 2 spoken sentences why performance may be affected or confirm it is healthy."
            )
            llm_res = llm_client.chat(
                messages=[{"role": "user", "content": summary_prompt}],
                num_predict=180,
                think=False,
            )
            return {
                "ok": True,
                "intent": "SYSTEM_DIAGNOSTICS",
                "task_state": "Verified",
                "action_result": {"diagnostics": diag, "gpu": gpu},
                "reply": llm_res["content"],
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 13. Explicit Memory Store ("remember ...")
        m_remember = re.match(r"^remember\s+(?:that\s+)?(.+)$", cleaned, re.IGNORECASE)
        if m_remember:
            note = m_remember.group(1).strip()
            store_res = memory_adapter.store(
                title=f"Voice Note: {note[:48]}",
                content=note,
                category="02_PROJECT_KNOWLEDGE",
                project="operation_jarvis",
                importance="normal",
            )
            ok = bool(store_res.get("ok"))
            return {
                "ok": ok,
                "intent": "MEMORY_STORE",
                "task_state": "Verified" if ok else "Failed",
                "action_result": store_res,
                "reply": "Saved to local JARVIS memory." if ok else f"Could not save memory: {store_res.get('error')}",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 14. Autonomous multi-step file/code/task execution
        from api.app import is_action_objective
        if is_action_objective(cleaned):
            from core.orchestrator import orchestrator
            task = orchestrator.execute_objective(cleaned)
            return {
                "ok": task.status.value == "COMPLETED",
                "intent": "AUTONOMOUS_TASK",
                "task_state": task.status.value,
                "task_id": task.task_id,
                "reply": task.final_outcome or f"Task {task.task_id} is {task.status.value}.",
                "duration_seconds": round(time.time() - t0, 2),
            }

        # 15. General Conversation + Read-Only Memory Context (Qwen default, Bonsai if selected)
        memories: List[Dict[str, Any]] = []
        try:
            memories = memory_adapter.search(cleaned, limit=3)
        except Exception:
            pass
        mem_context = "\n".join(f"- [{m.get('id')}]: {m.get('snippet')}" for m in memories) if memories else "None"
        sys_prompt = (
            "You are JARVIS, a concise, accurate, local-first AI workstation assistant on Windows 11.\n"
            "Answer clearly in 1-3 natural spoken sentences without markdown clutter, filler, or hidden reasoning.\n"
            "Capabilities available: local Qwen 3.5 9B & Bonsai 2-27B reasoning, Faster-Whisper voice input, "
            "Kokoro TTS speech output, SQLite FTS5 memory, Windows application control, and OpenSky desktop observation.\n"
            f"Relevant personal memories:\n{mem_context}"
        )
        res = llm_client.chat(
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": cleaned},
            ],
            model=model_override,
            num_predict=256,
            think=False,
        )
        return {
            "ok": True,
            "intent": "CONVERSATION",
            "task_state": "Verified",
            "sources": [m.get("id") for m in memories],
            "model": res.get("model", model_override or "qwen3.5:9b"),
            "reply": res["content"],
            "duration_seconds": round(time.time() - t0, 2),
        }


intent_router = IntentRouter()
