"""
Dual-Model Lifecycle and VRAM Safety Controller for Operation JARVIS.
Safely manages transitions between Qwen 3.5 9B (Ollama) and Ternary Bonsai 2-27B (PrismML llama.cpp).
Enforces single-model VRAM residency on the HP Victus RTX 4050 6GB GPU to prevent OOM/PCIe paging crashes.
"""
from contextlib import contextmanager
import enum
import json
import logging
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional
import httpx
import psutil

logger = logging.getLogger("jarvis.model_lifecycle")

BONSAI_ROOT = Path(r"C:\AI\Bonsai")
BONSAI_MODEL_FILE = BONSAI_ROOT / r"models\bonsai2-gguf\27B\Ternary-Bonsai-2-27B-PQ2_0.gguf"
BONSAI_MMPROJ_FILE = BONSAI_ROOT / r"models\bonsai2-gguf\27B\Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf"
BONSAI_BIN = BONSAI_ROOT / r"bin\cuda\llama-server.exe"
BONSAI_HEALTH_URL = "http://127.0.0.1:8080/health"

OLLAMA_TAGS_URL = "http://127.0.0.1:11434/api/tags"
OLLAMA_PS_URL = "http://127.0.0.1:11434/api/ps"

STATE_FILE = Path(r"C:\Users\Akshay aravind .rv\operation_jarvis\data\active_model.json")
MIN_BONSAI_RAM_GIB = 4.0


class LifecycleState(str, enum.Enum):
    OFFLINE = "OFFLINE"
    STARTING = "STARTING"
    LOADING = "LOADING"
    READY = "READY"
    BUSY = "BUSY"
    DRAINING = "DRAINING"
    STOPPING = "STOPPING"
    FAILED = "FAILED"
    RECOVERING = "RECOVERING"


class ModelLifecycleController:
    def __init__(self, min_switch_interval_sec: float = 2.0):
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        self._transition_lock = threading.RLock()
        self._state_lock = threading.Lock()
        self._state: LifecycleState = LifecycleState.OFFLINE
        self._active_requests: int = 0
        self._queued_requests: int = 0
        self._last_switch_at: float = 0.0
        self._min_switch_interval_sec = min_switch_interval_sec
        self._last_error: Optional[str] = None
        self._owned_bonsai_pid: Optional[int] = None

    @contextmanager
    def track_request(self):
        with self._state_lock:
            self._active_requests += 1
            if self._state == LifecycleState.READY:
                self._state = LifecycleState.BUSY
        try:
            yield
        finally:
            with self._state_lock:
                self._active_requests = max(0, self._active_requests - 1)
                if self._active_requests == 0 and self._state in (LifecycleState.BUSY, LifecycleState.DRAINING):
                    self._state = LifecycleState.READY

    def drain_requests(self, timeout_sec: float = 10.0) -> bool:
        """Waits bounded time for in-flight requests to finish before model switch."""
        with self._state_lock:
            if self._active_requests == 0:
                return True
            self._state = LifecycleState.DRAINING
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            with self._state_lock:
                if self._active_requests == 0:
                    return True
            time.sleep(0.1)
        with self._state_lock:
            if self._active_requests > 0 and self._state == LifecycleState.DRAINING:
                self._state = LifecycleState.BUSY
        return False

    def _set_state(self, state: LifecycleState, error: Optional[str] = None) -> None:
        with self._state_lock:
            self._state = state
            self._last_error = error

    def _read_persisted_state(self) -> Dict[str, Any]:
        if STATE_FILE.exists():
            try:
                data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {}

    def _save_transition_marker(self, target: str, phase: str) -> None:
        try:
            data = self._read_persisted_state()
            data["transition_target"] = target
            data["transition_phase"] = phase
            data["transition_ts"] = time.time()
            STATE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _clear_transition_marker(self) -> None:
        try:
            data = self._read_persisted_state()
            if "transition_phase" in data or "transition_target" in data:
                data.pop("transition_phase", None)
                data.pop("transition_target", None)
                data.pop("transition_ts", None)
                STATE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def get_host_memory(self) -> Dict[str, Any]:
        vm = psutil.virtual_memory()
        sm = psutil.swap_memory()
        return {
            "ram_total_gib": round(vm.total / (1024 ** 3), 3),
            "ram_available_gib": round(vm.available / (1024 ** 3), 3),
            "commit_used_gib": round((vm.used + sm.used) / (1024 ** 3), 3),
        }

    def get_gpu_telemetry(self) -> Dict[str, Any]:
        """Queries nvidia-smi for dedicated GPU VRAM utilization."""
        try:
            cmd = [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu",
                "--format=csv,noheader,nounits",
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            if res.returncode == 0 and res.stdout.strip():
                parts = [p.strip() for p in res.stdout.strip().split(",")]
                if len(parts) >= 5:
                    return {
                        "gpu_name": parts[0],
                        "memory_used_mib": int(parts[1]),
                        "memory_total_mib": int(parts[2]),
                        "gpu_utilization_pct": int(parts[3]),
                        "temperature_c": int(parts[4]),
                        "available": True,
                    }
        except Exception as e:
            logger.debug(f"nvidia-smi query failed: {e}")
        return {
            "gpu_name": "NVIDIA RTX 4050 Laptop GPU",
            "memory_used_mib": 0,
            "memory_total_mib": 6141,
            "gpu_utilization_pct": 0,
            "temperature_c": 0,
            "available": False,
        }

    def check_bonsai_status(self) -> Dict[str, Any]:
        """Checks if Bonsai llama-server is active and healthy on port 8080."""
        try:
            r = httpx.get(BONSAI_HEALTH_URL, timeout=1.5, trust_env=False)
            if r.status_code == 200:
                data = r.json()
                return {"running": True, "healthy": data.get("status") == "ok", "status": data.get("status")}
            return {"running": True, "healthy": False, "status": f"http_{r.status_code}"}
        except Exception:
            pass
        return {"running": False, "healthy": False, "status": "offline"}

    def check_ollama_status(self) -> Dict[str, Any]:
        """Checks if Ollama service is responsive and which models are resident in memory."""
        try:
            r = httpx.get(OLLAMA_TAGS_URL, timeout=1.5, trust_env=False)
            if r.status_code == 200:
                models = [m.get("name") for m in r.json().get("models", [])]
                loaded = []
                try:
                    r_ps = httpx.get(OLLAMA_PS_URL, timeout=1.5, trust_env=False)
                    if r_ps.status_code == 200:
                        loaded = [m.get("name") for m in r_ps.json().get("models", [])]
                except Exception:
                    pass
                return {"running": True, "healthy": True, "available_models": models, "loaded_models": loaded}
        except Exception:
            pass
        return {"running": False, "healthy": False, "available_models": [], "loaded_models": []}

    def get_status(self) -> Dict[str, Any]:
        """Returns unified system model status across Bonsai, Qwen, host RAM, and GPU VRAM."""
        bonsai = self.check_bonsai_status()
        ollama = self.check_ollama_status()
        gpu = self.get_gpu_telemetry()
        host_mem = self.get_host_memory()

        active = "none"
        derived_state = self._state
        if bonsai["healthy"]:
            active = "bonsai"
            derived_state = LifecycleState.BUSY if self._active_requests > 0 else LifecycleState.READY
        elif bonsai["running"]:
            active = "bonsai_loading"
            derived_state = LifecycleState.LOADING
        elif ollama["running"] and len(ollama.get("loaded_models", [])) > 0:
            active = "qwen"
            derived_state = LifecycleState.BUSY if self._active_requests > 0 else LifecycleState.READY
        elif ollama["running"]:
            active = "qwen_idle"
            derived_state = LifecycleState.READY
        elif self._state not in (LifecycleState.STARTING, LifecycleState.LOADING, LifecycleState.STOPPING, LifecycleState.FAILED, LifecycleState.RECOVERING):
            derived_state = LifecycleState.OFFLINE

        persisted = self._read_persisted_state()
        preferred = persisted.get("preferred_model", "auto")

        return {
            "active_engine": active,
            "lifecycle_state": derived_state.value,
            "preferred_mode": preferred,
            "active_requests": self._active_requests,
            "queued_requests": self._queued_requests,
            "interrupted_transition": persisted.get("transition_phase"),
            "last_error": self._last_error,
            "owned_bonsai_pid": self._owned_bonsai_pid,
            "bonsai": bonsai,
            "ollama": ollama,
            "gpu": gpu,
            "host_memory": host_mem,
            "vram_safe": gpu.get("available", False) and gpu.get("memory_used_mib", 0) < 5500,
        }

    def stop_bonsai(self) -> bool:
        """Terminates verified Bonsai llama-server processes and releases port 8080."""
        logger.info("Stopping Bonsai server...")
        self._set_state(LifecycleState.STOPPING)
        try:
            ps_cmd = """
            Get-CimInstance Win32_Process | Where-Object {
                ($_.Name -eq 'llama-server.exe' -or $_.Name -eq 'llama-cli.exe') -and
                ($_.CommandLine -like '*C:\\AI\\Bonsai*' -or $_.ExecutablePath -like '*C:\\AI\\Bonsai*')
            } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
            """
            result = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, timeout=10)
            if result.returncode != 0:
                logger.error("Bonsai process inspection or shutdown failed")
                self._set_state(LifecycleState.FAILED, "Bonsai shutdown command failed")
                return False
            time.sleep(1.0)
            stopped = not self.check_bonsai_status()["running"]
            if stopped:
                self._owned_bonsai_pid = None
                self._set_state(LifecycleState.OFFLINE)
            else:
                self._set_state(LifecycleState.FAILED, "Bonsai port still occupied after stop")
            return stopped
        except Exception as e:
            logger.error(f"Error stopping Bonsai: {e}")
            self._set_state(LifecycleState.FAILED, str(e))
            return False

    def unload_qwen_models(self) -> bool:
        """Unloads any managed Qwen models from Ollama to release VRAM."""
        logger.info("Unloading Qwen models from VRAM...")
        known = {"qwen3.5:9b", "qwen-batman:latest", "qwen-text:latest"}
        try:
            with httpx.Client(trust_env=False, timeout=5) as client:
                try:
                    response = client.get(OLLAMA_PS_URL)
                except httpx.ConnectError as exc:
                    cause = exc.__cause__
                    while cause is not None:
                        if isinstance(cause, ConnectionRefusedError):
                            return True
                        cause = cause.__cause__
                    raise
                response.raise_for_status()
                names = {model["name"] for model in response.json()["models"]}
                if names - known:
                    return False
                for name in sorted(names):
                    client.post(
                        "http://127.0.0.1:11434/api/generate",
                        json={"model": name, "keep_alive": 0},
                    ).raise_for_status()
            return True
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return False

    def verify_vram_released(self, target_mib: int = 1500, timeout_sec: float = 12.0) -> bool:
        """Waits until GPU dedicated VRAM drops below target threshold."""
        start = time.time()
        while time.time() - start < timeout_sec:
            gpu = self.get_gpu_telemetry()
            if gpu.get("available") and gpu.get("memory_used_mib", 9999) <= target_mib:
                return True
            time.sleep(0.5)
        return False

    def recover_interrupted_switch(self) -> Dict[str, Any]:
        """Detects and cleans up interrupted switch state without killing unrelated processes."""
        persisted = self._read_persisted_state()
        phase = persisted.get("transition_phase")
        if not phase:
            return {"ok": True, "recovered": False, "message": "No interrupted switch."}
        self._set_state(LifecycleState.RECOVERING)
        bonsai_st = self.check_bonsai_status()
        if bonsai_st["running"] and not bonsai_st["healthy"]:
            self.stop_bonsai()
        self._clear_transition_marker()
        self._set_state(LifecycleState.OFFLINE)
        return {"ok": True, "recovered": True, "previous_phase": phase}

    def switch_to_bonsai(self, timeout_sec: float = 45.0, force: bool = False) -> Dict[str, Any]:
        """
        Serialized transition to Ternary Bonsai 2-27B:
        1. Drain active requests and enforce anti-thrash cooldown.
        2. Unload Qwen from VRAM and verify GPU + RAM headroom.
        3. Start Bonsai llama-server with hybrid q8_0 KV cache (46 GPU layers).
        4. Poll /health on port 8080.
        """
        if not self._transition_lock.acquire(blocking=False):
            return {"ok": False, "active": "busy", "error": "Another model switch is already in progress."}
        try:
            logger.info("Switching active engine to Bonsai 2-27B...")
            bonsai_st = self.check_bonsai_status()
            if bonsai_st["healthy"]:
                self._save_state("bonsai")
                self._set_state(LifecycleState.READY)
                return {"ok": True, "active": "bonsai", "message": "Bonsai 2-27B is already online and healthy."}

            if bonsai_st["running"]:
                self._set_state(LifecycleState.LOADING)
                return {"ok": False, "active": "unready", "error": "Bonsai port is occupied but not ready."}

            now = time.monotonic()
            if not force and self._last_switch_at > 0 and (now - self._last_switch_at) < self._min_switch_interval_sec:
                return {"ok": False, "active": "cooldown", "error": "Switch cooldown active; preventing model thrash."}

            if not self.drain_requests(timeout_sec=10.0):
                return {"ok": False, "active": "busy", "error": "Active requests did not drain within 10s."}

            self._save_transition_marker("bonsai", "unloading_qwen")
            self._set_state(LifecycleState.STOPPING)

            if not self.unload_qwen_models():
                self._set_state(LifecycleState.FAILED, "Failed to unload managed Qwen models")
                return {"ok": False, "active": "failed", "error": "Could not confirm Ollama residency or unload its managed models."}
            if not self.verify_vram_released(target_mib=1800):
                self._set_state(LifecycleState.FAILED, "Insufficient GPU headroom")
                return {"ok": False, "active": "failed", "error": "Insufficient verified GPU headroom for Bonsai."}

            host_mem = self.get_host_memory()
            if host_mem["ram_available_gib"] < MIN_BONSAI_RAM_GIB:
                self._set_state(LifecycleState.FAILED, "Insufficient host RAM for Bonsai")
                return {
                    "ok": False,
                    "active": "failed",
                    "error": f"Insufficient physical RAM ({host_mem['ram_available_gib']:.2f} GiB < {MIN_BONSAI_RAM_GIB:.1f} GiB).",
                }

            self._save_transition_marker("bonsai", "starting_bonsai")
            self._set_state(LifecycleState.STARTING)

            server_args = (
                f'"{BONSAI_BIN}" -m "{BONSAI_MODEL_FILE}" --mmproj "{BONSAI_MMPROJ_FILE}" '
                f'--no-mmproj-offload -ngl 46 -fa on -c 8192 -ctk q8_0 -ctv q8_0 -np 1 '
                f'--host 127.0.0.1 --port 8080 --jinja --temp 0.7 --top-p 0.95 --top-k 20 --min-p 0.05'
            )

            ps_start = f"""
            $res = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{
                CommandLine = '{server_args}'
                CurrentDirectory = 'C:\\AI\\Bonsai\\bin\\cuda'
            }}
            "$($res.ReturnValue)|$($res.ProcessId)"
            """
            proc_res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_start], capture_output=True, text=True, timeout=10)
            if proc_res.stdout.strip() and "|" in proc_res.stdout.strip():
                ret_str, pid_str = proc_res.stdout.strip().split("|", 1)
                if ret_str == "0" and pid_str.isdigit():
                    self._owned_bonsai_pid = int(pid_str)

            self._set_state(LifecycleState.LOADING)
            start_wait = time.time()
            ready = False
            while time.time() - start_wait < timeout_sec:
                if self.check_bonsai_status()["healthy"]:
                    ready = True
                    break
                time.sleep(1.0)

            if not ready:
                self._set_state(LifecycleState.FAILED, f"Bonsai failed healthcheck within {timeout_sec}s")
                return {"ok": False, "active": "failed", "error": f"Bonsai failed to become healthy within {timeout_sec}s."}

            self._clear_transition_marker()
            self._save_state("bonsai")
            self._last_switch_at = time.monotonic()
            self._set_state(LifecycleState.READY)
            gpu = self.get_gpu_telemetry()
            return {
                "ok": True,
                "active": "bonsai",
                "message": "Bonsai 2-27B successfully loaded into CUDA (46 layers, q8_0 KV).",
                "vram_used_mib": gpu.get("memory_used_mib"),
            }
        finally:
            self._transition_lock.release()

    def switch_to_qwen(self, timeout_sec: float = 30.0, force: bool = False) -> Dict[str, Any]:
        """
        Serialized transition to Qwen 3.5 9B:
        1. Reuse if already resident and Bonsai is offline.
        2. Stop verified Bonsai server and verify VRAM release.
        3. Ensure Ollama service is active.
        """
        if not self._transition_lock.acquire(blocking=False):
            return {"ok": False, "active": "busy", "error": "Another model switch is already in progress."}
        try:
            logger.info("Switching active engine to Qwen 3.5 9B...")
            ollama_st = self.check_ollama_status()
            if not self.check_bonsai_status()["running"] and ollama_st.get("loaded_models"):
                if any(name in {"qwen3.5:9b", "qwen-batman:latest", "qwen-text:latest"} for name in ollama_st["loaded_models"]):
                    self._save_state("qwen")
                    self._set_state(LifecycleState.READY)
                    return {"ok": True, "active": "qwen", "message": "Qwen is already resident."}

            bonsai_st = self.check_bonsai_status()
            now = time.monotonic()
            if bonsai_st["running"] and not force and self._last_switch_at > 0 and (now - self._last_switch_at) < self._min_switch_interval_sec:
                return {"ok": False, "active": "cooldown", "error": "Switch cooldown active; preventing model thrash."}

            if not self.drain_requests(timeout_sec=10.0):
                return {"ok": False, "active": "busy", "error": "Active requests did not drain within 10s."}

            self._save_transition_marker("qwen", "stopping_bonsai")
            if bonsai_st["running"] and not self.stop_bonsai():
                self._set_state(LifecycleState.FAILED, "Unable to stop Bonsai service")
                return {"ok": False, "active": "failed", "error": "Unable to stop the Bonsai service."}
            if not self.verify_vram_released(target_mib=1500):
                self._set_state(LifecycleState.FAILED, "Unable to verify GPU headroom for Qwen")
                return {"ok": False, "active": "failed", "error": "Unable to verify GPU headroom for Qwen."}

            self._save_transition_marker("qwen", "starting_ollama")
            self._set_state(LifecycleState.STARTING)
            ollama_st = self.check_ollama_status()
            if not ollama_st["running"]:
                ps_start_ollama = """
                $ollamaExe = (Get-Command 'ollama' -ErrorAction SilentlyContinue).Source
                if (-not $ollamaExe) { $ollamaExe = 'C:\\Users\\Akshay aravind .rv\\AppData\\Local\\Programs\\Ollama\\ollama.exe' }
                Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
                    CommandLine = "`"$ollamaExe`" serve"
                } | Out-Null
                """
                subprocess.run(["powershell", "-NoProfile", "-Command", ps_start_ollama], capture_output=True, timeout=10)

                start = time.time()
                while time.time() - start < timeout_sec:
                    if self.check_ollama_status()["running"]:
                        break
                    time.sleep(1.0)
                else:
                    self._set_state(LifecycleState.FAILED, "Ollama startup timed out")
                    return {"ok": False, "active": "failed", "error": "Ollama startup timed out."}

            self._clear_transition_marker()
            self._save_state("qwen")
            self._last_switch_at = time.monotonic()
            self._set_state(LifecycleState.READY)
            return {"ok": True, "active": "qwen", "message": "Qwen 3.5 (Ollama) active. VRAM released for Qwen execution."}
        finally:
            self._transition_lock.release()

    def set_auto_mode(self) -> Dict[str, Any]:
        """Enables intelligent auto-routing between Qwen and Bonsai based on task complexity."""
        self._save_state("auto")
        return {"ok": True, "active": "auto", "message": "Auto-routing enabled: Qwen for low-latency; Bonsai for complex reasoning."}

    def ensure_model_active(self, target: str) -> bool:
        """Ensures that the required target model is running before executing inference."""
        target_norm = target.lower()
        if "bonsai" in target_norm:
            res = self.switch_to_bonsai()
            return res.get("ok", False)
        elif "qwen" in target_norm:
            res = self.switch_to_qwen()
            return res.get("ok", False)
        return True

    def _save_state(self, mode: str):
        try:
            data = self._read_persisted_state()
            data["preferred_model"] = mode
            data["updated_at"] = time.time()
            STATE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass


model_lifecycle = ModelLifecycleController()
