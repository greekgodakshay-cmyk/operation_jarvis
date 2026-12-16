"""
Unified Model Management CLI for Operation JARVIS.
Controls transitions between Qwen 3.5 9B and Ternary Bonsai 2-27B.
Commands:
  python cli/jarvis_model.py status
  python cli/jarvis_model.py qwen
  python cli/jarvis_model.py bonsai
  python cli/jarvis_model.py auto
"""
import sys
import json
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.model_lifecycle import model_lifecycle

def print_header(title: str):
    print("\n" + "=" * 60)
    print(f"  OPERATION JARVIS — {title}")
    print("=" * 60)

def cmd_status():
    print_header("MODEL & VRAM STATUS")
    st = model_lifecycle.get_status()
    active = st["active_engine"].upper()
    print(f"Active Engine:       {active}")
    print(f"Preferred Mode:      {st.get('preferred_mode', 'auto').upper()}")
    
    bonsai_st = st["bonsai"]
    b_color = "ONLINE (Healthy)" if bonsai_st["healthy"] else ("RUNNING" if bonsai_st["running"] else "OFFLINE")
    print(f"Bonsai 2-27B:        {b_color} (Port 8080)")
    
    ollama_st = st["ollama"]
    o_color = "ONLINE (Healthy)" if ollama_st["healthy"] else "OFFLINE"
    print(f"Qwen / Ollama:       {o_color} (Port 11434)")
    if ollama_st.get("loaded_models"):
        print(f"  Loaded Models:     {', '.join(ollama_st['loaded_models'])}")
        
    gpu = st["gpu"]
    print(f"GPU Accelerator:     {gpu.get('gpu_name')}")
    print(f"VRAM Allocated:      {gpu.get('memory_used_mib')} MiB / {gpu.get('memory_total_mib')} MiB")
    print(f"GPU Temp:            {gpu.get('temperature_c')} °C")
    print(f"VRAM Safety Status:  {'SAFE' if st['vram_safe'] else 'WARNING: LOW HEADROOM'}")
    print("=" * 60 + "\n")

def cmd_switch_bonsai():
    print_header("SWITCHING TO TERNARY BONSAI 2-27B")
    print("Stopping conflicting models and allocating 40 CUDA layers into VRAM...")
    res = model_lifecycle.switch_to_bonsai()
    if res.get("ok"):
        print(f"[OK] {res.get('message')}")
        gpu = model_lifecycle.get_gpu_telemetry()
        print(f"     Dedicated VRAM: {gpu.get('memory_used_mib')} MiB / {gpu.get('memory_total_mib')} MiB")
        print("     Bonsai is ready for agentic execution and complex reasoning.")
    else:
        print(f"[ERR] Failed to switch to Bonsai: {res.get('error')}")
        sys.exit(1)
    print("=" * 60 + "\n")

def cmd_switch_qwen():
    print_header("SWITCHING TO QWEN 3.5 9B")
    print("Stopping Bonsai llama-server and ensuring Ollama runtime...")
    res = model_lifecycle.switch_to_qwen()
    if res.get("ok"):
        print(f"[OK] {res.get('message')}")
        gpu = model_lifecycle.get_gpu_telemetry()
        print(f"     Dedicated VRAM: {gpu.get('memory_used_mib')} MiB / {gpu.get('memory_total_mib')} MiB")
        print("     Qwen 3.5 is ready for everyday low-latency execution.")
    else:
        print(f"[ERR] Failed to switch to Qwen: {res.get('error')}")
        sys.exit(1)
    print("=" * 60 + "\n")

def cmd_set_auto():
    print_header("ENABLING INTELLIGENT AUTO-ROUTING")
    res = model_lifecycle.set_auto_mode()
    print(f"[OK] {res.get('message')}")
    print("     The orchestrator will intelligently select Qwen or Bonsai based on task complexity.")
    print("=" * 60 + "\n")

def main():
    if len(sys.argv) < 2:
        cmd_status()
        print("Usage: jarvis-model [status | qwen | bonsai | auto]")
        return

    sub = sys.argv[1].lower().strip()
    if sub in ["status", "st", "-s"]:
        cmd_status()
    elif sub in ["bonsai", "b", "27b"]:
        cmd_switch_bonsai()
    elif sub in ["qwen", "q", "9b"]:
        cmd_switch_qwen()
    elif sub in ["auto", "a"]:
        cmd_set_auto()
    else:
        print(f"Unknown subcommand: '{sub}'")
        print("Valid subcommands: status, qwen, bonsai, auto")
        sys.exit(1)

if __name__ == "__main__":
    main()
