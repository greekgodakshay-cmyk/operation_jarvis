"""
Verified Windows Application Discovery & Registry for Operation JARVIS.

Discovers installed applications through legitimate Windows mechanisms:
1. Start Menu .lnk shortcuts (resolved via Windows Script Host COM)
2. Windows Registry App Paths (HKLM & HKCU)
3. Packaged/Store/System StartApps (Get-StartApps -> shell:AppsFolder\\<AppID>)
4. Explicit user-defined aliases (data/app_aliases.json) & safe system protocols

Tracks running processes, active foreground window, and last-opened application.
Never guesses arbitrary paths and never executes raw natural language as shell commands.
"""
import ctypes
from ctypes import wintypes
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import psutil

logger = logging.getLogger("jarvis.app_registry")

DATA_DIR = Path(r"C:\Users\Akshay aravind .rv\operation_jarvis\data")
ALIASES_FILE = DATA_DIR / "app_aliases.json"
CACHE_FILE = DATA_DIR / "app_registry_cache.json"

user32 = ctypes.windll.user32 if sys.platform == "win32" else None
SW_RESTORE = 9
WM_CLOSE = 0x0010

# Core built-in Windows utilities & common alias mappings (verified against system discovery)
DEFAULT_ALIASES: Dict[str, List[str]] = {
    "google chrome": ["chrome", "google chrome", "web browser", "browser"],
    "davinci resolve": ["davinci resolve", "davinci", "resolve"],
    "visual studio code": ["vscode", "vs code", "visual studio code", "code"],
    "file explorer": ["file explorer", "explorer", "files", "windows explorer"],
    "windows settings": ["settings", "windows settings", "system settings", "pc settings"],
    "task manager": ["task manager", "taskmgr"],
    "calculator": ["calculator", "calc"],
    "notepad": ["notepad", "text editor"],
    "microsoft edge": ["edge", "msedge", "microsoft edge"],
    "spotify": ["spotify", "music"],
    "opensky": ["opensky", "open sky"],
    "student assignment tracker": ["student assignment tracker", "assignment tracker", "student internship tracker"],
}

CORE_PROTOCOLS: Dict[str, Dict[str, Any]] = {
    "windows settings": {
        "app_id": "windows_settings",
        "name": "Windows Settings",
        "aliases": ["settings", "windows settings", "system settings", "pc settings"],
        "executable_path": None,
        "app_user_model_id": None,
        "protocol_uri": "ms-settings:",
        "launch_method": "protocol",
        "process_names": ["SystemSettings.exe"],
        "permission_tier": "registered_safe",
        "allowed_capabilities": ["open", "focus", "close"],
    },
    "file explorer": {
        "app_id": "file_explorer",
        "name": "File Explorer",
        "aliases": ["file explorer", "explorer", "files", "windows explorer"],
        "executable_path": r"C:\Windows\explorer.exe",
        "app_user_model_id": "Microsoft.Windows.Explorer",
        "protocol_uri": None,
        "launch_method": "exe",
        "process_names": ["explorer.exe"],
        "permission_tier": "registered_safe",
        "allowed_capabilities": ["open", "open_folder", "focus"],
    },
    "task manager": {
        "app_id": "task_manager",
        "name": "Task Manager",
        "aliases": ["task manager", "taskmgr"],
        "executable_path": r"C:\Windows\System32\Taskmgr.exe",
        "app_user_model_id": None,
        "protocol_uri": None,
        "launch_method": "exe",
        "process_names": ["Taskmgr.exe", "taskmgr.exe"],
        "permission_tier": "registered_safe",
        "allowed_capabilities": ["open", "focus", "close"],
    },
    "notepad": {
        "app_id": "notepad",
        "name": "Notepad",
        "aliases": ["notepad", "text editor", "windows notepad"],
        "executable_path": r"C:\Windows\System32\notepad.exe",
        "app_user_model_id": "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
        "protocol_uri": None,
        "launch_method": "uwp",
        "process_names": ["Notepad.exe", "notepad.exe"],
        "permission_tier": "registered_safe",
        "allowed_capabilities": ["open", "focus", "close", "type"],
    },
    "calculator": {
        "app_id": "calculator",
        "name": "Calculator",
        "aliases": ["calculator", "calc"],
        "executable_path": r"C:\Windows\System32\calc.exe",
        "app_user_model_id": "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
        "protocol_uri": None,
        "launch_method": "uwp",
        "process_names": ["CalculatorApp.exe", "calc.exe"],
        "permission_tier": "registered_safe",
        "allowed_capabilities": ["open", "focus", "close"],
    },
}

SKIP_SHORTCUT_PATTERNS = re.compile(
    r"\b(?:uninstall|readme|release notes|documentation|manual|help|license|sdk|samples|website|support)\b",
    re.IGNORECASE,
)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


class WindowsAppRegistry:
    def __init__(self):
        self._apps: Dict[str, Dict[str, Any]] = {}
        self._last_opened_app_id: Optional[str] = None
        self._last_opened_pids: List[int] = []
        self._last_refresh: float = 0.0
        self._ensure_aliases_file()
        self.refresh(force=True)

    def _ensure_aliases_file(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not ALIASES_FILE.exists():
            initial = {
                "aliases": DEFAULT_ALIASES,
                "custom_apps": {},
            }
            ALIASES_FILE.write_text(json.dumps(initial, indent=2), encoding="utf-8")

    def _load_user_aliases(self) -> Dict[str, Any]:
        try:
            if ALIASES_FILE.exists():
                return json.loads(ALIASES_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
        return {"aliases": DEFAULT_ALIASES, "custom_apps": {}}

    def _discover_app_paths_registry(self) -> List[Dict[str, Any]]:
        """Reads HKLM & HKCU App Paths registry entries."""
        discovered: List[Dict[str, Any]] = []
        if sys.platform != "win32":
            return discovered
        try:
            import winreg
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    key = winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths")
                except OSError:
                    continue
                idx = 0
                while True:
                    try:
                        subname = winreg.EnumKey(key, idx)
                        idx += 1
                    except OSError:
                        break
                    try:
                        subkey = winreg.OpenKey(key, subname)
                        val, _ = winreg.QueryValueEx(subkey, "")
                        winreg.CloseKey(subkey)
                        if not val or not isinstance(val, str):
                            continue
                        exe_path = os.path.expandvars(val.strip().strip('"'))
                        if os.path.isfile(exe_path) and exe_path.lower().endswith(".exe"):
                            stem = Path(subname).stem
                            display = Path(exe_path).stem if stem.lower() == "chrome" else stem
                            if stem.lower() == "chrome":
                                display = "Google Chrome"
                            elif stem.lower() == "msedge":
                                display = "Microsoft Edge"
                            elif stem.lower() == "resolve":
                                display = "DaVinci Resolve"
                            discovered.append({
                                "name": display,
                                "executable_path": exe_path,
                                "process_names": [Path(exe_path).name],
                                "launch_method": "exe",
                                "source": "registry_app_paths",
                            })
                    except OSError:
                        continue
                winreg.CloseKey(key)
        except Exception as exc:
            logger.debug(f"App Paths registry scan error: {exc}")
        return discovered

    def _discover_start_menu_shortcuts(self) -> List[Dict[str, Any]]:
        """Resolves Start Menu .lnk shortcuts to verified executable targets via WScript.Shell."""
        discovered: List[Dict[str, Any]] = []
        if sys.platform != "win32":
            return discovered
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            shell = win32com.client.Dispatch("WScript.Shell")
            dirs = [
                Path(r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs"),
                Path.home() / r"AppData\Roaming\Microsoft\Windows\Start Menu\Programs",
            ]
            for base in dirs:
                if not base.exists():
                    continue
                for root, _, files in os.walk(base):
                    for f in files:
                        if not f.lower().endswith(".lnk"):
                            continue
                        stem = re.sub(r"\s+", " ", Path(f).stem).strip()
                        if SKIP_SHORTCUT_PATTERNS.search(stem):
                            continue
                        lnk_path = os.path.join(root, f)
                        try:
                            sc = shell.CreateShortcut(lnk_path)
                            target = (sc.TargetPath or "").strip()
                            if target and os.path.isfile(target) and target.lower().endswith(".exe"):
                                discovered.append({
                                    "name": stem,
                                    "executable_path": target,
                                    "shortcut_path": lnk_path,
                                    "process_names": [Path(target).name],
                                    "launch_method": "exe",
                                    "source": "start_menu_lnk",
                                })
                        except Exception:
                            continue
        except Exception as exc:
            logger.debug(f"Start Menu .lnk scan error: {exc}")
        return discovered

    def _discover_start_apps(self) -> List[Dict[str, Any]]:
        """Discovers registered Windows StartApps (UWP / Store / Packaged Win32)."""
        discovered: List[Dict[str, Any]] = []
        if sys.platform != "win32":
            return discovered
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Get-StartApps | ConvertTo-Json -Compress"],
                capture_output=True,
                text=True,
                timeout=8,
            )
            if res.returncode == 0 and res.stdout.strip():
                items = json.loads(res.stdout)
                if isinstance(items, dict):
                    items = [items]
                for item in items:
                    name = (item.get("Name") or "").strip()
                    appid = (item.get("AppID") or "").strip()
                    if not name or not appid or SKIP_SHORTCUT_PATTERNS.search(name):
                        continue
                    is_exe = appid.lower().endswith(".exe") and os.path.isfile(appid)
                    entry: Dict[str, Any] = {
                        "name": name,
                        "app_user_model_id": None if is_exe else appid,
                        "executable_path": appid if is_exe else None,
                        "launch_method": "exe" if is_exe else "uwp",
                        "process_names": [Path(appid).name] if is_exe else [],
                        "source": "start_apps",
                    }
                    if "resolve" in name.lower():
                        entry["process_names"] = ["Resolve.exe"]
                    elif "spotify" in name.lower():
                        entry["process_names"] = ["Spotify.exe"]
                    elif "chrome" in name.lower():
                        entry["process_names"] = ["chrome.exe"]
                    elif "calculator" in name.lower():
                        entry["process_names"] = ["CalculatorApp.exe", "calc.exe"]
                    elif "code" in name.lower():
                        entry["process_names"] = ["Code.exe"]
                    discovered.append(entry)
        except Exception as exc:
            logger.debug(f"Get-StartApps scan error: {exc}")
        return discovered

    def refresh(self, force: bool = False) -> int:
        """Refreshes the verified Windows application registry."""
        if not force and (time.time() - self._last_refresh < 300.0) and self._apps:
            return len(self._apps)

        user_cfg = self._load_user_aliases()
        alias_map: Dict[str, List[str]] = dict(DEFAULT_ALIASES)
        for k, v in (user_cfg.get("aliases") or {}).items():
            alias_map[k.lower()] = list(v)

        registry: Dict[str, Dict[str, Any]] = {}

        def _upsert(item: Dict[str, Any]) -> None:
            name = item["name"].strip()
            aid = item.get("app_id") or _slug(name)
            existing = registry.get(aid)
            if not existing:
                aliases = set([name.lower()])
                for a in item.get("aliases") or []:
                    aliases.add(a.lower())
                for alias_key, alias_vals in alias_map.items():
                    if name.lower() == alias_key or name.lower() in [x.lower() for x in alias_vals]:
                        aliases.update(x.lower() for x in alias_vals)
                registry[aid] = {
                    "app_id": aid,
                    "name": name,
                    "aliases": sorted(aliases),
                    "executable_path": item.get("executable_path"),
                    "app_user_model_id": item.get("app_user_model_id"),
                    "protocol_uri": item.get("protocol_uri"),
                    "shortcut_path": item.get("shortcut_path"),
                    "launch_method": item.get("launch_method", "exe"),
                    "process_names": list(dict.fromkeys(item.get("process_names") or [])),
                    "permission_tier": item.get("permission_tier", "registered_safe"),
                    "allowed_capabilities": item.get("allowed_capabilities") or ["open", "focus", "close"],
                    "source": item.get("source", "system"),
                }
            else:
                if not existing["executable_path"] and item.get("executable_path"):
                    existing["executable_path"] = item["executable_path"]
                    existing["launch_method"] = "exe"
                if not existing["app_user_model_id"] and item.get("app_user_model_id"):
                    existing["app_user_model_id"] = item["app_user_model_id"]
                for pn in item.get("process_names") or []:
                    if pn not in existing["process_names"]:
                        existing["process_names"].append(pn)

        for proto in CORE_PROTOCOLS.values():
            _upsert(proto)
        for entry in self._discover_app_paths_registry():
            _upsert(entry)
        for entry in self._discover_start_menu_shortcuts():
            _upsert(entry)
        for entry in self._discover_start_apps():
            _upsert(entry)

        # Register OpenSky if present at its verified isolated installation
        opensky_exe = Path(r"C:\AI\Opensky\bin\Opensky.exe")
        if opensky_exe.is_file():
            _upsert({
                "app_id": "opensky",
                "name": "Opensky",
                "aliases": ["opensky", "open sky"],
                "executable_path": str(opensky_exe),
                "launch_method": "exe",
                "process_names": ["Opensky.exe"],
                "permission_tier": "registered_safe",
                "source": "verified_local_install",
            })

        # Explicit user-defined custom apps (only if executable/target exists)
        for custom_name, custom_def in (user_cfg.get("custom_apps") or {}).items():
            if not isinstance(custom_def, dict):
                continue
            exe = custom_def.get("executable_path")
            if exe and not os.path.isfile(exe):
                continue
            _upsert({
                "app_id": _slug(custom_name),
                "name": custom_def.get("name") or custom_name,
                "aliases": custom_def.get("aliases") or [custom_name.lower()],
                "executable_path": exe,
                "app_user_model_id": custom_def.get("app_user_model_id"),
                "protocol_uri": custom_def.get("protocol_uri"),
                "launch_method": custom_def.get("launch_method", "exe"),
                "process_names": custom_def.get("process_names") or ([Path(exe).name] if exe else []),
                "permission_tier": custom_def.get("permission_tier", "registered_safe"),
                "source": "user_alias",
            })

        self._apps = registry
        self._last_refresh = time.time()
        try:
            CACHE_FILE.write_text(
                json.dumps({"updated_at": self._last_refresh, "count": len(registry), "apps": list(registry.values())}, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass
        return len(self._apps)

    def list_applications(self, filter_query: str = "", limit: int = 100) -> List[Dict[str, Any]]:
        self.refresh()
        q = (filter_query or "").strip().lower()
        running_names = {p.name().lower() for p in psutil.process_iter(["name"]) if p.info.get("name")}
        items: List[Dict[str, Any]] = []
        for app in sorted(self._apps.values(), key=lambda x: x["name"].lower()):
            if q and q not in app["name"].lower() and not any(q in a for a in app["aliases"]):
                continue
            is_running = any(pn.lower() in running_names for pn in app["process_names"])
            items.append({**app, "running": is_running})
            if len(items) >= limit:
                break
        return items

    def resolve_app(self, query: str) -> Optional[Dict[str, Any]]:
        """Resolves a natural app name against verified registered applications."""
        self.refresh()
        clean = re.sub(r"^(?:the|my)\s+", "", (query or "").strip().lower())
        clean = re.sub(r"\s+app(?:lication)?$", "", clean).strip()
        if not clean:
            return None

        # 1. Exact app_id or name or alias
        for app in self._apps.values():
            if clean == app["app_id"] or clean == app["name"].lower() or clean in app["aliases"]:
                return app

        # 2. Substring match on verified name or alias (deterministic shortest match)
        candidates = []
        for app in self._apps.values():
            if clean in app["name"].lower() or any(clean in a for a in app["aliases"]):
                candidates.append(app)
        if candidates:
            candidates.sort(key=lambda a: len(a["name"]))
            return candidates[0]

        return None

    def get_running_processes(self, process_names: List[str]) -> List[psutil.Process]:
        targets = {n.lower() for n in process_names}
        found = []
        for p in psutil.process_iter(["pid", "name", "exe"]):
            try:
                if (p.info.get("name") or "").lower() in targets:
                    found.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return found

    def get_window_handles(self, pids: List[int]) -> List[Tuple[int, str]]:
        if not user32 or not pids:
            return []
        pid_set = set(pids)
        hwnds: List[Tuple[int, str]] = []

        def callback(hwnd, _extra):
            lp_pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(lp_pid))
            if lp_pid.value in pid_set and user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value.strip()
                    if title and title not in ("Default IME", "MSCTFIME UI", "CiceroUIWndFrame"):
                        hwnds.append((hwnd, title))
            return True

        wndenum = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(wndenum(callback), 0)
        return hwnds

    def get_active_window(self) -> Dict[str, Any]:
        """Returns the currently focused Windows foreground application and title."""
        if not user32:
            return {"ok": False, "error": "Windows UI APIs unavailable."}
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return {"ok": False, "error": "No active foreground window."}
        lp_pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(lp_pid))
        pid = lp_pid.value
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1) if length > 0 else None
        if buf is not None:
            user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip() if buf is not None else ""
        proc_name = ""
        exe_path = ""
        try:
            proc = psutil.Process(pid)
            proc_name = proc.name()
            exe_path = proc.exe()
        except Exception:
            pass
        return {
            "ok": True,
            "hwnd": int(hwnd),
            "pid": pid,
            "process_name": proc_name,
            "window_title": title,
            "executable_path": exe_path,
        }

    def open_application(self, app_query: str, reuse_existing: bool = True, focus: bool = True) -> Dict[str, Any]:
        """Launches a verified registered Windows application and confirms startup (with exe->uwp fallback)."""
        app = self.resolve_app(app_query)
        if not app:
            return {
                "ok": False,
                "status": "NOT_REGISTERED",
                "requires_approval": True,
                "error": f"'{app_query}' is not in the verified Windows application registry. Register it or check installation.",
            }

        name = app["name"]
        proc_names = app.get("process_names") or []
        running_before = self.get_running_processes(proc_names) if proc_names else []

        # Reuse existing visible instance when requested
        reuse_ids = ("google_chrome", "microsoft_edge", "visual_studio_code", "davinci_resolve", "notepad", "calculator", "opensky")
        if reuse_existing and running_before and app["app_id"] in reuse_ids:
            pids = [p.pid for p in running_before]
            hwnds = self.get_window_handles(pids)
            if hwnds:
                focused = False
                if focus and user32:
                    focused = self._force_foreground(hwnds[0][0])
                self._last_opened_app_id = app["app_id"]
                self._last_opened_pids = pids
                return {
                    "ok": True,
                    "status": "VERIFIED",
                    "already_running": True,
                    "app": name,
                    "app_id": app["app_id"],
                    "pids": pids,
                    "hwnd": hwnds[0][0],
                    "window_title": hwnds[0][1],
                    "foreground": focused,
                    "message": f"{name} is already running and has been brought to focus.",
                }

        method = app.get("launch_method", "exe")
        exe = app.get("executable_path")
        aumid = app.get("app_user_model_id")
        proto = app.get("protocol_uri")

        # Prefer UWP activation for packaged Notepad even if a stale cache entry had launch_method='exe'
        if app["app_id"] == "notepad" and aumid and "!" in aumid:
            method = "uwp"

        def _try_launch(selected_method: str) -> Tuple[bool, Optional[int], str]:
            try:
                if selected_method == "exe" and exe:
                    if not os.path.isfile(exe):
                        return False, None, f"Verified executable missing: {exe}"
                    proc = subprocess.Popen(
                        [exe],
                        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                        close_fds=True,
                        shell=False,
                    )
                    return True, proc.pid, ""
                elif selected_method == "uwp" and aumid:
                    proc = subprocess.Popen(
                        [r"C:\Windows\explorer.exe", f"shell:AppsFolder\\{aumid}"],
                        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                        close_fds=True,
                        shell=False,
                    )
                    return True, proc.pid, ""
                elif selected_method == "protocol" and proto and re.match(r"^[a-z0-9-]+:$", proto):
                    os.startfile(proto)
                    return True, None, ""
                return False, None, f"No valid launch target for {name} (method={selected_method})."
            except Exception as exc:
                return False, None, f"Failed to launch {name}: {exc}"

        attempts = [method]
        if method == "exe" and aumid and "!" in str(aumid):
            attempts.append("uwp")
        elif method == "uwp" and exe and os.path.isfile(exe):
            attempts.append("exe")

        last_err = ""
        for attempt_method in attempts:
            started, launched_pid, err = _try_launch(attempt_method)
            if not started:
                last_err = err
                continue

            # Verify process and/or visible window started
            verified_pids: List[int] = []
            verified_hwnd: Optional[int] = None
            window_title = ""
            for _ in range(18):  # up to 5.4s
                time.sleep(0.3)
                if proc_names:
                    procs = self.get_running_processes(proc_names)
                    if procs:
                        verified_pids = [p.pid for p in procs]
                        hwnds = self.get_window_handles(verified_pids)
                        if hwnds:
                            verified_hwnd = hwnds[0][0]
                            window_title = hwnds[0][1]
                            break
                elif launched_pid and psutil.pid_exists(launched_pid):
                    verified_pids = [launched_pid]
                    break

            if verified_pids or attempt_method == "protocol":
                focused = False
                if focus and verified_hwnd and user32:
                    focused = self._force_foreground(verified_hwnd)
                self._last_opened_app_id = app["app_id"]
                self._last_opened_pids = verified_pids
                return {
                    "ok": True,
                    "status": "VERIFIED",
                    "app": name,
                    "app_id": app["app_id"],
                    "launch_method": attempt_method,
                    "executable_path": exe,
                    "pids": verified_pids,
                    "hwnd": verified_hwnd,
                    "window_title": window_title,
                    "window_available": verified_hwnd is not None,
                    "foreground": focused,
                    "message": f"{name} launched and verified running.",
                }
            last_err = f"{name} was initiated via {attempt_method} but running window could not be verified within 5.4s."

        return {
            "ok": False,
            "status": "FAILED",
            "app": name,
            "error": last_err or f"Failed to launch {name}.",
        }

    def _force_foreground(self, hwnd: int) -> bool:
        """Brings hwnd to foreground and verifies GetForegroundWindow() == hwnd."""
        if not user32 or not hwnd:
            return False
        try:
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
            if user32.GetForegroundWindow() == hwnd:
                return True
            # Safe AttachThreadInput fallback when Windows blocks background foreground theft
            fg = user32.GetForegroundWindow()
            cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
            fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
            target_tid = user32.GetWindowThreadProcessId(hwnd, None)
            if fg_tid and fg_tid != cur_tid:
                user32.AttachThreadInput(cur_tid, fg_tid, True)
            if target_tid and target_tid != cur_tid:
                user32.AttachThreadInput(cur_tid, target_tid, True)
            try:
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
            finally:
                if fg_tid and fg_tid != cur_tid:
                    user32.AttachThreadInput(cur_tid, fg_tid, False)
                if target_tid and target_tid != cur_tid:
                    user32.AttachThreadInput(cur_tid, target_tid, False)
            time.sleep(0.08)
            return user32.GetForegroundWindow() == hwnd
        except Exception:
            return False

    def get_app_state(self, app_query: str) -> Dict[str, Any]:
        """Distinguishes installed/discoverable/launchable/running/window_available/foreground/interaction_supported."""
        app = self.resolve_app(app_query)
        if not app:
            return {"ok": False, "installed": False, "discoverable": False, "launchable": False, "running": False, "window_available": False, "foreground": False, "interaction_supported": False}
        procs = self.get_running_processes(app.get("process_names") or [])
        pids = [p.pid for p in procs]
        hwnds = self.get_window_handles(pids) if pids else []
        fg = user32.GetForegroundWindow() if user32 else 0
        is_fg = any(h == fg for h, _ in hwnds)
        launchable = bool(
            (app.get("executable_path") and os.path.isfile(app["executable_path"]))
            or app.get("app_user_model_id")
            or app.get("protocol_uri")
        )
        return {
            "ok": True,
            "app_id": app["app_id"],
            "name": app["name"],
            "installed": True,
            "discoverable": True,
            "launchable": launchable,
            "running": bool(procs),
            "window_available": bool(hwnds),
            "hwnd": hwnds[0][0] if hwnds else None,
            "window_title": hwnds[0][1] if hwnds else "",
            "foreground": is_fg,
            "interaction_supported": app["app_id"] in ("notepad", "calculator", "microsoft_edge", "google_chrome"),
        }

    def close_last_opened(self) -> Dict[str, Any]:
        """Gracefully closes only the application most recently opened by JARVIS."""
        if not self._last_opened_app_id:
            return {"ok": False, "status": "FAILED", "error": "No recently opened application is tracked in this session."}
        return self.close_application(self._last_opened_app_id)

    def close_application(self, app_query: str) -> Dict[str, Any]:
        """Gracefully closes a registered application; never terminates unrelated processes."""
        app = self.resolve_app(app_query)
        if not app:
            return {"ok": False, "status": "NOT_REGISTERED", "error": f"Application '{app_query}' is not registered."}
        proc_names = app.get("process_names") or []
        if not proc_names:
            return {"ok": False, "status": "FAILED", "error": f"No process identifier recorded for {app['name']}."}

        procs = self.get_running_processes(proc_names)
        if not procs:
            return {"ok": True, "status": "VERIFIED", "app": app["name"], "message": f"{app['name']} is not running."}

        pids = [p.pid for p in procs]
        if user32:
            for hwnd, _ in self.get_window_handles(pids):
                try:
                    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                except Exception:
                    pass
        time.sleep(0.8)
        remaining = self.get_running_processes(proc_names)
        for p in remaining:
            try:
                p.terminate()
            except Exception:
                pass
        time.sleep(0.8)
        still_running = self.get_running_processes(proc_names)
        if not still_running:
            return {"ok": True, "status": "VERIFIED", "app": app["name"], "message": f"{app['name']} closed cleanly."}
        return {"ok": False, "status": "FAILED", "app": app["name"], "error": f"{app['name']} still has {len(still_running)} process(es) running."}

    def focus_application(self, app_query: str) -> Dict[str, Any]:
        app = self.resolve_app(app_query)
        if not app:
            return {"ok": False, "status": "NOT_REGISTERED", "error": f"Application '{app_query}' is not registered."}
        procs = self.get_running_processes(app.get("process_names") or [])
        if not procs:
            return {"ok": False, "status": "FAILED", "error": f"{app['name']} is not currently running."}
        pids = [p.pid for p in procs]
        hwnds = self.get_window_handles(pids)
        if hwnds and user32:
            hwnd, title = hwnds[0]
            focused = self._force_foreground(hwnd)
            return {
                "ok": True,
                "status": "VERIFIED" if focused else "PARTIAL",
                "app": app["name"],
                "app_id": app["app_id"],
                "hwnd": hwnd,
                "window_title": title,
                "foreground": focused,
                "message": f"Switched to {app['name']}." if focused else f"Restored {app['name']} window (foreground lock prevented focus).",
            }
        return {"ok": False, "status": "FAILED", "error": f"No visible window found for {app['name']}."}


app_registry = WindowsAppRegistry()
