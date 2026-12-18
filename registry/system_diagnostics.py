"""
Windows 11 System Diagnostics and Process Forensics for Operation JARVIS.
Provides native, safe inspection of Event Logs, TCP listening sockets, Windows Services, and Hardware Telemetry.
"""
import json
import os
import subprocess
import psutil
from typing import Any, Dict, List, Optional

def tool_windows_diagnostics(
    diagnostic_type: str = "system_info",
    filter_query: Optional[str] = None,
    limit: int = 10
) -> Dict[str, Any]:
    """
    Inspects Windows 11 system diagnostics safely:
    - 'system_info': CPU, RAM, disk, and live GPU VRAM utilization.
    - 'battery': Current charge, AC status, design/full-charge capacity, battery health %, and cycle count.
    - 'storage': All mounted storage drives with free/total/used metrics.
    - 'event_logs': Recent Windows System/Application warning and error events.
    - 'network_ports': Active TCP listening ports and local sockets.
    - 'services': Windows service health and status.
    """
    dtype = diagnostic_type.lower().strip()
    limit = max(1, min(limit, 50))  # bounded limit

    if dtype in ("battery", "battery_health", "battery_status", "power"):
        import tempfile
        import xml.etree.ElementTree as ET

        bat_psutil = None
        try:
            bat_psutil = psutil.sensors_battery()
        except Exception:
            bat_psutil = None

        result: Dict[str, Any] = {
            "ok": True,
            "diagnostic_type": "battery",
            "battery_present": bat_psutil is not None,
            "charge_percent": round(float(bat_psutil.percent), 1) if bat_psutil is not None else None,
            "plugged_in": bool(bat_psutil.power_plugged) if bat_psutil is not None else None,
            "secs_left": int(bat_psutil.secsleft) if (bat_psutil is not None and bat_psutil.secsleft not in (-1, -2)) else None,
            "design_capacity_mwh": None,
            "full_charge_capacity_mwh": None,
            "health_percent": None,
            "cycle_count": None,
            "chemistry": None,
            "source": "psutil",
        }

        # Query real battery report XML in an isolated temp path and clean up immediately
        tmp_xml = os.path.join(tempfile.gettempdir(), f"jarvis_battery_{os.getpid()}.xml")
        try:
            proc = subprocess.run(
                ["powercfg.exe", "/batteryreport", "/xml", "/output", tmp_xml],
                capture_output=True, text=True, timeout=12,
            )
            if proc.returncode == 0 and os.path.isfile(tmp_xml):
                tree = ET.parse(tmp_xml)
                root = tree.getroot()
                ns_strip = lambda tag: tag.split("}", 1)[-1] if "}" in tag else tag
                for elem in root.iter():
                    t = ns_strip(elem.tag)
                    txt = (elem.text or "").strip()
                    if not txt:
                        continue
                    if t == "DesignCapacity" and result["design_capacity_mwh"] is None:
                        try:
                            result["design_capacity_mwh"] = int(txt)
                        except ValueError:
                            pass
                    elif t == "FullChargeCapacity" and result["full_charge_capacity_mwh"] is None:
                        try:
                            result["full_charge_capacity_mwh"] = int(txt)
                        except ValueError:
                            pass
                    elif t == "CycleCount" and result["cycle_count"] is None:
                        try:
                            val = int(txt)
                            if val > 0:
                                result["cycle_count"] = val
                        except ValueError:
                            pass
                    elif t == "Chemistry" and result["chemistry"] is None:
                        result["chemistry"] = txt
                result["source"] = "powercfg_xml+psutil"
        except Exception as exc:
            result["powercfg_note"] = str(exc)
        finally:
            try:
                if os.path.isfile(tmp_xml):
                    os.remove(tmp_xml)
            except Exception:
                pass

        # Fallback to Win32 CIM WMI if powercfg XML lacked capacities
        if result["design_capacity_mwh"] is None or result["full_charge_capacity_mwh"] is None:
            try:
                cim = subprocess.run(
                    [
                        "powershell.exe", "-NoProfile", "-Command",
                        "Get-CimInstance -Namespace root\\wmi -ClassName BatteryStaticData,BatteryFullChargedCapacity -ErrorAction SilentlyContinue | Select-Object DesignedCapacity,FullChargedCapacity | ConvertTo-Json -Compress"
                    ],
                    capture_output=True, text=True, timeout=8,
                )
                if cim.returncode == 0 and cim.stdout.strip():
                    data = json.loads(cim.stdout)
                    items = data if isinstance(data, list) else [data]
                    for it in items:
                        if isinstance(it, dict):
                            if it.get("DesignedCapacity") and result["design_capacity_mwh"] is None:
                                result["design_capacity_mwh"] = int(it["DesignedCapacity"])
                            if it.get("FullChargedCapacity") and result["full_charge_capacity_mwh"] is None:
                                result["full_charge_capacity_mwh"] = int(it["FullChargedCapacity"])
                    result["source"] = result["source"] + "+wmi"
            except Exception:
                pass

        dc = result["design_capacity_mwh"]
        fc = result["full_charge_capacity_mwh"]
        if dc and fc and dc > 0:
            result["health_percent"] = round((fc / dc) * 100.0, 2)
            result["degradation_percent"] = round(max(0.0, 100.0 - result["health_percent"]), 2)
            result["design_capacity_wh"] = round(dc / 1000.0, 2)
            result["full_charge_capacity_wh"] = round(fc / 1000.0, 2)
            result["capacity_summary"] = f"Design {dc} mWh ({result['design_capacity_wh']} Wh), Full charge {fc} mWh ({result['full_charge_capacity_wh']} Wh), Health {result['health_percent']}%"
            result["battery_present"] = True
        elif dc:
            result["design_capacity_wh"] = round(dc / 1000.0, 2)
        elif fc:
            result["full_charge_capacity_wh"] = round(fc / 1000.0, 2)

        if not result["battery_present"] and dc is None and fc is None:
            result["ok"] = False
            result["error"] = "No battery telemetry detected on this system."
        return result

    elif dtype in ("storage", "disks", "drives", "disk"):
        drives = []
        for part in psutil.disk_partitions(all=False):
            if "cdrom" in part.opts or not part.fstype:
                continue
            try:
                du = psutil.disk_usage(part.mountpoint)
                drives.append({
                    "mount": part.mountpoint,
                    "device": part.device,
                    "fstype": part.fstype,
                    "total_gb": round(du.total / (1024**3), 2),
                    "used_gb": round(du.used / (1024**3), 2),
                    "free_gb": round(du.free / (1024**3), 2),
                    "percent_used": du.percent,
                })
            except Exception:
                continue
        return {"ok": True, "diagnostic_type": "storage", "count": len(drives), "drives": drives}

    elif dtype in ("system_info", "telemetry", "hardware"):
        # Hardware Telemetry (live GPU query instead of static placeholder)
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage("C:\\")
        gpu_info = "Unknown GPU"
        vram_info: Dict[str, Any] = {"status": "unavailable"}
        try:
            from core.model_lifecycle import ModelLifecycleController
            gt = ModelLifecycleController().get_gpu_telemetry()
            if gt and gt.get("available"):
                gpu_info = gt.get("gpu_name") or "NVIDIA GPU"
                used_mib = gt.get("memory_used_mib")
                total_mib = gt.get("memory_total_mib")
                free_mib = gt.get("memory_free_mib")
                if free_mib is None and used_mib is not None and total_mib is not None:
                    free_mib = max(0, int(total_mib) - int(used_mib))
                util_pct = gt.get("utilization_percent")
                if util_pct is None:
                    util_pct = gt.get("gpu_utilization_pct")
                vram_info = {
                    "used_mib": used_mib,
                    "free_mib": free_mib,
                    "reserved_mib": gt.get("memory_reserved_mib"),
                    "total_mib": total_mib,
                    "used_mb": used_mib,
                    "free_mb": free_mib,
                    "total_mb": total_mib,
                    "utilization_percent": util_pct,
                    "temperature_c": gt.get("temperature_c"),
                    "sampled_at": gt.get("sampled_at"),
                    "status": "operational",
                }
        except Exception as exc:
            vram_info = {"status": "error", "error": str(exc)}

        bat = None
        try:
            bat = psutil.sensors_battery()
        except Exception:
            bat = None

        return {
            "ok": True,
            "diagnostic_type": "system_info",
            "os": "Windows 11",
            "cpu_cores_logical": psutil.cpu_count(logical=True),
            "cpu_cores_physical": psutil.cpu_count(logical=False),
            "cpu_percent": psutil.cpu_percent(interval=0.1),
            "ram_total_gb": round(vm.total / (1024**3), 2),
            "ram_used_gb": round(vm.used / (1024**3), 2),
            "ram_available_gb": round(vm.available / (1024**3), 2),
            "ram_percent": vm.percent,
            "disk_c_total_gb": round(disk.total / (1024**3), 2),
            "disk_c_free_gb": round(disk.free / (1024**3), 2),
            "battery_charge_percent": round(float(bat.percent), 1) if bat else None,
            "battery_plugged_in": bool(bat.power_plugged) if bat else None,
            "gpu": gpu_info,
            "vram": vram_info
        }

    elif dtype in ("active_models", "models", "runtime", "loaded_models", "ai_models"):
        import urllib.request
        from datetime import datetime as _dt
        sampled_at = _dt.now().isoformat(timespec="seconds")
        ollama_reachable = False
        ollama_loaded: List[Dict[str, Any]] = []
        ollama_available: List[str] = []
        try:
            with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=1.5) as resp:
                if resp.status == 200:
                    ollama_reachable = True
                    data = json.loads(resp.read().decode("utf-8"))
                    for m in data.get("models") or []:
                        ollama_loaded.append({
                            "name": m.get("name") or m.get("model"),
                            "size_mib": round(float(m.get("size", 0)) / (1024**2), 1),
                            "size_vram_mib": round(float(m.get("size_vram", 0)) / (1024**2), 1),
                            "expires_at": m.get("expires_at"),
                            "context_length": m.get("context_length"),
                        })
        except Exception:
            pass
        try:
            with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.5) as resp:
                if resp.status == 200:
                    ollama_reachable = True
                    data = json.loads(resp.read().decode("utf-8"))
                    ollama_available = [m.get("name") for m in (data.get("models") or []) if m.get("name")]
        except Exception:
            pass

        bonsai_online = False
        bonsai_status: Dict[str, Any] = {"running": False, "healthy": False, "status": "offline"}
        lifecycle_state = "unknown"
        try:
            from core.model_lifecycle import ModelLifecycleController
            ctrl = ModelLifecycleController()
            bonsai_status = ctrl.check_bonsai_status()
            bonsai_online = bool(bonsai_status.get("running") and bonsai_status.get("healthy"))
            lifecycle_state = ctrl._state.value
        except Exception:
            pass

        return {
            "ok": True,
            "diagnostic_type": "active_models",
            "sampled_at": sampled_at,
            "ollama_reachable": ollama_reachable,
            "ollama_loaded_models": ollama_loaded,
            "ollama_installed_models": ollama_available,
            "bonsai_online": bonsai_online,
            "bonsai_status": bonsai_status,
            "lifecycle_state": lifecycle_state,
            "primary_provider": "local_ollama_qwen",
            "cloud_llm_fallback": False,
        }

    elif dtype in ("network_ports", "ports", "netstat", "sockets"):
        # TCP Listening ports
        active_ports = []
        try:
            for conn in psutil.net_connections(kind="tcp"):
                if conn.status == "LISTEN" and conn.laddr:
                    port = conn.laddr.port
                    ip = conn.laddr.ip
                    pid = conn.pid
                    proc_name = "unknown"
                    if pid:
                        try:
                            proc_name = psutil.Process(pid).name()
                        except Exception:
                            pass
                    
                    if filter_query and filter_query.lower() not in proc_name.lower() and filter_query not in str(port):
                        continue
                        
                    active_ports.append({
                        "ip": ip,
                        "port": port,
                        "pid": pid,
                        "process": proc_name
                    })
                    if len(active_ports) >= limit:
                        break
        except Exception as e:
            return {"ok": False, "error": f"Failed to retrieve socket connections: {str(e)}"}

        return {
            "ok": True,
            "diagnostic_type": "network_ports",
            "count": len(active_ports),
            "listening_ports": active_ports
        }

    elif dtype in ("services", "service"):
        # Windows Services
        matched_services = []
        try:
            ps_cmd = [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                f"Get-Service | Select-Object -Property Name, DisplayName, Status, StartType | ConvertTo-Json -Compress"
            ]
            res = subprocess.run(ps_cmd, capture_output=True, text=True, timeout=10)
            if res.returncode == 0 and res.stdout.strip():
                data = json.loads(res.stdout)
                if isinstance(data, dict):
                    data = [data]
                for s in data:
                    s_name = s.get("Name", "")
                    s_disp = s.get("DisplayName", "")
                    if filter_query:
                        fq = filter_query.lower()
                        if fq not in s_name.lower() and fq not in s_disp.lower():
                            continue
                    matched_services.append({
                        "name": s_name,
                        "display_name": s_disp,
                        "status": "Running" if s.get("Status") == 4 else "Stopped",
                        "start_type": s.get("StartType", 0)
                    })
                    if len(matched_services) >= limit:
                        break
        except Exception as e:
            return {"ok": False, "error": f"Failed to query Windows services: {str(e)}"}

        return {
            "ok": True,
            "diagnostic_type": "services",
            "count": len(matched_services),
            "services": matched_services
        }

    elif dtype in ("event_logs", "events", "logs", "eventlog"):
        # Windows Event Logs (Errors and Warnings)
        events = []
        log_name = "Application"
        if filter_query and "system" in filter_query.lower():
            log_name = "System"
        try:
            ps_cmd = [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                f"Get-WinEvent -FilterHashtable @{{LogName='{log_name}'; Level=1,2,3}} -MaxEvents {limit} | "
                f"Select-Object -Property TimeCreated, ProviderName, Id, LevelDisplayName, Message | ConvertTo-Json -Compress"
            ]
            res = subprocess.run(ps_cmd, capture_output=True, text=True, timeout=12)
            if res.returncode == 0 and res.stdout.strip():
                raw = json.loads(res.stdout)
                if isinstance(raw, dict):
                    raw = [raw]
                for ev in raw:
                    msg = ev.get("Message", "")
                    if len(msg) > 300:
                        msg = msg[:300] + "..."
                    events.append({
                        "time": ev.get("TimeCreated"),
                        "source": ev.get("ProviderName"),
                        "event_id": ev.get("Id"),
                        "level": ev.get("LevelDisplayName"),
                        "message": msg
                    })
        except Exception as e:
            return {"ok": False, "error": f"Failed to retrieve event logs: {str(e)}"}

        return {
            "ok": True,
            "diagnostic_type": "event_logs",
            "log_name": log_name,
            "count": len(events),
            "events": events
        }

    else:
        return {
            "ok": False,
            "error": f"Unknown diagnostic_type '{diagnostic_type}'. Supported: 'system_info', 'active_models', 'battery', 'storage', 'event_logs', 'network_ports', 'services'."
        }
