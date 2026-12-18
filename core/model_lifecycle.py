"""
Dual-Model Lifecycle and VRAM Safety Controller for Operation JARVIS.
Safely manages transitions between Qwen 3.5 9B (Ollama) and Ternary Bonsai 2-27B (PrismML llama.cpp).
Enforces single-model VRAM residency on the HP Victus RTX 4050 6GB GPU to prevent OOM/PCIe paging crashes.
"""
import json
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
import httpx

logger = logging.getLogger("jarvis.model_lifecycle")

BONSAI_ROOT = Path(r"C:\AI\Bonsai")
BONSAI_MODEL_FILE = BONSAI_ROOT / r"models\bonsai2-gguf\27B\Ternary-Bonsai-2-27B-PQ2_0.gguf"
BONSAI_MMPROJ_FILE = BONSAI_ROOT / r"models\bonsai2-gguf\27B\Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf"
BONSAI_BIN = BONSAI_ROOT / r"bin\cuda\llama-server.exe"
BONSAI_HEALTH_URL = "http://127.0.0.1:8080/health"

OLLAMA_TAGS_URL = "http://127.0.0.1:11434/api/tags"
OLLAMA_PS_URL = "http://127.0.0.1:11434/api/ps"

STATE_FILE = Path(r"C:\Users\Akshay aravind .rv\operation_jarvis\data\active_model.json")

class ModelLifecycleController:
    def __init__(self):
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)

    def get_gpu_telemetry(self) -> Dict[str, Any]:
        """Queries nvidia-smi for dedicated GPU VRAM utilization."""
        try:
            cmd = ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits"]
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
                        "available": True
                    }
        except Exception as e:
            logger.debug(f"nvidia-smi query failed: {e}")
        return {
            "gpu_name": "NVIDIA RTX 4050 Laptop GPU",
            "memory_used_mib": 0,
            "memory_total_mib": 6141,
            "gpu_utilization_pct": 0,
            "temperature_c": 0,
            "available": False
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
            r = httpx.get(OLLAMA_TAGS_URL, timeout=1.5)
            if r.status_code == 200:
                models = [m.get("name") for m in r.json().get("models", [])]
                loaded = []
                try:
                    r_ps = httpx.get(OLLAMA_PS_URL, timeout=1.5)
                    if r_ps.status_code == 200:
                        loaded = [m.get("name") for m in r_ps.json().get("models", [])]
                except Exception:
                    pass
                return {"running": True, "healthy": True, "available_models": models, "loaded_models": loaded}
        except Exception:
            pass
        return {"running": False, "healthy": False, "available_models": [], "loaded_models": []}

    def get_status(self) -> Dict[str, Any]:
        """Returns unified system model status across Bonsai, Qwen, and GPU VRAM."""
        bonsai = self.check_bonsai_status()
        ollama = self.check_ollama_status()
        gpu = self.get_gpu_telemetry()

        active = "none"
        if bonsai["healthy"]:
            active = "bonsai"
        elif ollama["running"] and len(ollama.get("loaded_models", [])) > 0:
            active = "qwen"
        elif ollama["running"]:
            active = "qwen_idle"

        # Check recorded preference
        preferred = "auto"
        if STATE_FILE.exists():
            try:
                data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                preferred = data.get("preferred_model", "auto")
            except Exception:
                pass

        return {
            "active_engine": active,
            "preferred_mode": preferred,
            "bonsai": bonsai,
            "ollama": ollama,
            "gpu": gpu,
            "vram_safe": gpu.get("memory_used_mib", 0) < 5500
        }

    def stop_bonsai(self) -> bool:
        """Terminates all Bonsai llama-server processes and releases port 8080."""
        logger.info("Stopping Bonsai server...")
        try:
            # PowerShell command matching bonsai-stop logic
            ps_cmd = """
            Get-CimInstance Win32_Process | Where-Object {
                ($_.Name -eq 'llama-server.exe' -or $_.Name -eq 'llama-cli.exe') -and
                ($_.CommandLine -like '*C:\\AI\\Bonsai*' -or $_.ExecutablePath -like '*C:\\AI\\Bonsai*')
            } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
            """
            result = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, timeout=10)
            if result.returncode != 0:
                logger.error("Bonsai process inspection or shutdown failed")
                return False
            time.sleep(1.0)
            return not self.check_bonsai_status()["running"]
        except Exception as e:
            logger.error(f"Error stopping Bonsai: {e}")
            return False

    def unload_qwen_models(self) -> bool:
        """Unloads any active Qwen models from Ollama to release VRAM."""
        logger.info("Unloading Qwen models from VRAM...")
        known = {"qwen3.5:9b", "qwen-batman:latest", "qwen-text:latest"}
        try:
            with httpx.Client(trust_env=False, timeout=5) as client:
                try:
                    response = client.get(OLLAMA_PS_URL)
                except httpx.ConnectError as exc:
                    # A refused connection means the daemon is already stopped.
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
                    client.post("http://127.0.0.1:11434/api/generate",
                                json={"model": name, "keep_alive": 0}).raise_for_status()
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

    def switch_to_bonsai(self, timeout_sec: float = 45.0) -> Dict[str, Any]:
        """
        Switches active reasoning engine to Ternary Bonsai 2-27B:
        1. Unloads Qwen from VRAM.
        2. Verifies VRAM release.
        3. Starts Bonsai llama-server.
        4. Waits for health endpoint on port 8080.
        """
        logger.info("Switching active engine to Bonsai 2-27B...")

        # If already healthy, no need to restart
        bonsai_st = self.check_bonsai_status()
        if bonsai_st["healthy"]:
            self._save_state("bonsai")
            return {"ok": True, "active": "bonsai", "message": "Bonsai 2-27B is already online and healthy."}

        if bonsai_st["running"]:
            return {"ok": False, "active": "unready", "error": "Bonsai port is occupied but not ready."}

        # 1. Unload Qwen
        if not self.unload_qwen_models():
            return {"ok": False, "active": "failed", "error": "Could not confirm Ollama residency or unload its managed models."}
        if not self.verify_vram_released(target_mib=1800):
            return {"ok": False, "active": "failed", "error": "Insufficient verified GPU headroom for Bonsai."}

        # 2. Start Bonsai via Win32_Process
        server_args = (
            f'"{BONSAI_BIN}" -m "{BONSAI_MODEL_FILE}" --mmproj "{BONSAI_MMPROJ_FILE}" '
            f'--no-mmproj-offload -ngl 40 -fa on -c 8192 -np 1 --host 127.0.0.1 --port 8080 '
            f'--jinja --temp 0.7 --top-p 0.95 --top-k 20 --min-p 0.05'
        )

        ps_start = f"""
        $res = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{
            CommandLine = '{server_args}'
            CurrentDirectory = 'C:\\AI\\Bonsai\\bin\\cuda'
        }}
        $res.ReturnValue
        """
        subprocess.run(["powershell", "-NoProfile", "-Command", ps_start], capture_output=True, timeout=10)

        # 3. Poll health
        start_wait = time.time()
        ready = False
        while time.time() - start_wait < timeout_sec:
            if self.check_bonsai_status()["healthy"]:
                ready = True
                break
            time.sleep(1.0)

        if not ready:
            return {"ok": False, "active": "failed", "error": f"Bonsai failed to become healthy within {timeout_sec}s."}

        self._save_state("bonsai")
        gpu = self.get_gpu_telemetry()
        return {
            "ok": True,
            "active": "bonsai",
            "message": "Bonsai 2-27B successfully loaded into CUDA (40 layers).",
            "vram_used_mib": gpu.get("memory_used_mib")
        }

    def switch_to_qwen(self, timeout_sec: float = 30.0) -> Dict[str, Any]:
        """
        Switches active reasoning engine to Qwen 3.5 9B:
        1. Stops Bonsai server.
        2. Verifies VRAM release.
        3. Ensures Ollama service is active.
        """
        logger.info("Switching active engine to Qwen 3.5 9B...")

        # 1. Stop Bonsai
        ollama_st = self.check_ollama_status()
        if not self.check_bonsai_status()["running"] and ollama_st.get("loaded_models"):
            if any(name in {"qwen3.5:9b", "qwen-batman:latest", "qwen-text:latest"} for name in ollama_st["loaded_models"]):
                self._save_state("qwen")
                return {"ok": True, "active": "qwen", "message": "Qwen is already resident."}
        bonsai_st = self.check_bonsai_status()
        if bonsai_st["running"] and not self.stop_bonsai():
            return {"ok": False, "active": "failed", "error": "Unable to stop the Bonsai service."}
        if not self.verify_vram_released(target_mib=1500):
            return {"ok": False, "active": "failed", "error": "Unable to verify GPU headroom for Qwen."}

        # 2. Check/Start Ollama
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

            # Poll Ollama health
            start = time.time()
            while time.time() - start < timeout_sec:
                if self.check_ollama_status()["running"]:
                    break
                time.sleep(1.0)
            else:
                return {"ok": False, "active": "failed", "error": "Ollama startup timed out."}

        self._save_state("qwen")
        return {"ok": True, "active": "qwen", "message": "Qwen 3.5 (Ollama) active. VRAM released for Qwen execution."}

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
            data = {"preferred_model": mode, "updated_at": time.time()}
            STATE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

model_lifecycle = ModelLifecycleController()
