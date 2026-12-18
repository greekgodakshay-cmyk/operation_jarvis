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
SW_SHOWMINIMIZED = 2
SW_MAXIMIZE = 3
SW_MINIMIZE = 6
SW_RESTORE = 9
WM_CLOSE = 0x0010

# Core built-in Windows utilities & common alias mappings (verified against system discovery)
DEFAULT_ALIASES: Dict[str, List[str]] = {
    "google chrome": ["chrome", "google chrome", "web browser", "browser"],
    "brave": ["brave", "brave browser", "brave-browser"],
    "firefox": ["firefox", "mozilla firefox", "ff"],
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
                            elif stem.lower() == "brave":
                                display = "Brave"
                            elif stem.lower() == "firefox":
                                display = "Firefox"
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

    def _get_window_title(self, hwnd: int) -> str:
        if not user32 or not hwnd:
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip()

    def _get_window_class(self, hwnd: int) -> str:
        if not user32 or not hwnd:
            return ""
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        return buf.value.strip()

    def _get_window_pid(self, hwnd: int) -> int:
        if not user32 or not hwnd:
            return 0
        lp_pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(lp_pid))
        return int(lp_pid.value)

    def _find_uwp_child_pids(self, frame_hwnd: int) -> List[int]:
        """Finds owning process ID(s) of child CoreWindow(s) inside an ApplicationFrameWindow."""
        if not user32 or not frame_hwnd:
            return []
        child_pids: List[int] = []
        frame_pid = self._get_window_pid(frame_hwnd)

        def child_cb(chwnd, _extra):
            cpid = self._get_window_pid(chwnd)
            if cpid and cpid != frame_pid:
                ccls = self._get_window_class(chwnd)
                if ccls in ("Windows.UI.Core.CoreWindow", "Windows.UI.Composition.DesktopWindowContentBridge") or cpid not in child_pids:
                    if cpid not in child_pids:
                        child_pids.append(cpid)
            return True

        wndenum = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumChildWindows(frame_hwnd, wndenum(child_cb), 0)
        return child_pids

    def _get_window_handles_for_app(self, app: Dict[str, Any], pids: Optional[List[int]] = None) -> List[Tuple[int, str]]:
        """
        Finds top-level visible windows belonging to a registered app, properly handling
        BOTH Win32 apps and UWP apps hosted inside ApplicationFrameHost.exe (Calculator, Settings, etc.).
        """
        if not user32:
            return []
        proc_names = [n.lower() for n in (app.get("process_names") or [])]
        if pids is None:
            procs = self.get_running_processes(proc_names) if proc_names else []
            pids = [p.pid for p in procs]
        pid_set = set(pids)
        app_id = (app.get("app_id") or "").lower()
        app_name_lower = (app.get("name") or "").lower()

        hwnds: List[Tuple[int, str]] = []
        seen: set = set()
        ignored_titles = ("Default IME", "MSCTFIME UI", "CiceroUIWndFrame", "Program Manager")

        def callback(hwnd, _extra):
            if not user32.IsWindowVisible(hwnd):
                return True
            title = self._get_window_title(hwnd)
            if not title or title in ignored_titles:
                return True
            wcls = self._get_window_class(hwnd)
            if wcls == "Windows.UI.Core.CoreWindow":
                # Detached UWP CoreWindow ghost exposed while ApplicationFrameWindow is minimized — never treat as the top-level frame!
                return True
            wpid = self._get_window_pid(hwnd)

            matched = False
            if pid_set and wpid in pid_set:
                matched = True
            elif wcls == "ApplicationFrameWindow":
                # UWP hosted window: inspect child CoreWindow PIDs
                child_pids = self._find_uwp_child_pids(hwnd)
                if pid_set and any(cp in pid_set for cp in child_pids):
                    matched = True
                elif app_id == "calculator" and title.lower() in ("calculator", "scientific calculator"):
                    matched = True
                elif app_id == "windows_settings" and title.lower() == "settings":
                    matched = True
                elif app_name_lower and title.lower() == app_name_lower:
                    matched = True

            if matched and hwnd not in seen:
                seen.add(hwnd)
                hwnds.append((int(hwnd), title))
            return True

        wndenum = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(wndenum(callback), 0)
        return hwnds

    def get_window_handles(self, pids: List[int]) -> List[Tuple[int, str]]:
        """Enumerates visible top-level windows owned by pids, including UWP ApplicationFrameWindow hosts."""
        if not user32 or not pids:
            return []
        pid_set = set(pids)
        hwnds: List[Tuple[int, str]] = []
        seen: set = set()
        ignored_titles = ("Default IME", "MSCTFIME UI", "CiceroUIWndFrame", "Program Manager")

        def callback(hwnd, _extra):
            if not user32.IsWindowVisible(hwnd):
                return True
            title = self._get_window_title(hwnd)
            if not title or title in ignored_titles:
                return True
            wcls = self._get_window_class(hwnd)
            if wcls == "Windows.UI.Core.CoreWindow":
                return True
            wpid = self._get_window_pid(hwnd)
            matched = wpid in pid_set
            if not matched and wcls == "ApplicationFrameWindow":
                child_pids = self._find_uwp_child_pids(hwnd)
                if any(cp in pid_set for cp in child_pids):
                    matched = True
            if matched and hwnd not in seen:
                seen.add(hwnd)
                hwnds.append((int(hwnd), title))
            return True

        wndenum = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(wndenum(callback), 0)
        return hwnds

    def get_window_state(self, hwnd: int) -> Dict[str, Any]:
        """Returns verified Win32 state flags for a specific window handle."""
        if not user32 or not hwnd:
            return {"exists": False, "visible": False, "minimized": False, "maximized": False, "foreground": False}
        exists = bool(user32.IsWindow(hwnd))
        if not exists:
            return {"exists": False, "visible": False, "minimized": False, "maximized": False, "foreground": False}
        return {
            "exists": True,
            "hwnd": int(hwnd),
            "title": self._get_window_title(hwnd),
            "class_name": self._get_window_class(hwnd),
            "pid": self._get_window_pid(hwnd),
            "visible": bool(user32.IsWindowVisible(hwnd)),
            "minimized": bool(user32.IsIconic(hwnd)),
            "maximized": bool(user32.IsZoomed(hwnd)),
            "foreground": int(user32.GetForegroundWindow()) == int(hwnd),
        }

    def list_windows(self, app_query: Optional[str] = None, limit: int = 40) -> List[Dict[str, Any]]:
        """Lists visible desktop windows with verified identity, state, and UWP host metadata."""
        if not user32:
            return []
        target_app = self.resolve_app(app_query) if app_query else None
        if target_app:
            pairs = self._get_window_handles_for_app(target_app)
            out: List[Dict[str, Any]] = []
            for hwnd, title in pairs[:limit]:
                st = self.get_window_state(hwnd)
                child_pids = self._find_uwp_child_pids(hwnd) if st.get("class_name") == "ApplicationFrameWindow" else []
                out.append({
                    **st,
                    "app_id": target_app["app_id"],
                    "app_name": target_app["name"],
                    "is_uwp": st.get("class_name") == "ApplicationFrameWindow",
                    "host_pid": st.get("pid") if child_pids else None,
                    "content_pids": child_pids,
                })
            return out

        fg = int(user32.GetForegroundWindow())
        ignored = ("Default IME", "MSCTFIME UI", "CiceroUIWndFrame", "Program Manager", "Windows Input Experience")
        windows: List[Dict[str, Any]] = []

        def callback(hwnd, _extra):
            if len(windows) >= limit or not user32.IsWindowVisible(hwnd):
                return True
            title = self._get_window_title(hwnd)
            if not title or title in ignored:
                return True
            wpid = self._get_window_pid(hwnd)
            wcls = self._get_window_class(hwnd)
            if wcls == "Windows.UI.Core.CoreWindow":
                return True
            is_uwp = (wcls == "ApplicationFrameWindow")
            child_pids = self._find_uwp_child_pids(hwnd) if is_uwp else []
            eff_pid = child_pids[0] if child_pids else wpid
            pname = ""
            try:
                pname = psutil.Process(eff_pid).name()
            except Exception:
                pass
            windows.append({
                "hwnd": int(hwnd),
                "title": title,
                "class_name": wcls,
                "pid": eff_pid,
                "host_pid": wpid if is_uwp else None,
                "process_name": pname,
                "is_uwp": is_uwp,
                "minimized": bool(user32.IsIconic(hwnd)),
                "maximized": bool(user32.IsZoomed(hwnd)),
                "foreground": int(hwnd) == fg,
            })
            return True

        wndenum = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(wndenum(callback), 0)
        return windows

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

    def open_application(
        self,
        app_query: str,
        reuse_existing: bool = True,
        focus: bool = True,
        new_instance: bool = False,
    ) -> Dict[str, Any]:
        """Launches or reuses a verified registered Windows application and confirms usable window state."""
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
        pids_before = [p.pid for p in running_before]

        # Default behavior: reuse ANY matching usable existing window (including UWP ApplicationFrameWindow)
        # unless the operator explicitly asked for a new instance.
        if reuse_existing and not new_instance:
            hwnds = self._get_window_handles_for_app(app, pids=pids_before)
            if hwnds:
                hwnd, title = hwnds[0]
                was_minimized = bool(user32.IsIconic(hwnd)) if user32 else False
                focused = False
                if focus and user32:
                    focused = self._force_foreground(hwnd)
                st = self.get_window_state(hwnd)
                self._last_opened_app_id = app["app_id"]
                self._last_opened_pids = pids_before
                return {
                    "ok": True,
                    "status": "VERIFIED",
                    "already_running": True,
                    "reused": True,
                    "was_minimized": was_minimized,
                    "restored": was_minimized and not st.get("minimized", True),
                    "app": name,
                    "app_id": app["app_id"],
                    "aumid": app.get("app_user_model_id"),
                    "pids": pids_before,
                    "hwnd": hwnd,
                    "window_title": title,
                    "window_available": True,
                    "foreground": focused,
                    "window_state": st,
                    "message": (
                        f"Restored and focused existing {name} window."
                        if was_minimized
                        else f"{name} is already running and its existing window has been focused."
                    ),
                }

        method = app.get("launch_method", "exe")
        exe = app.get("executable_path")
        aumid = app.get("app_user_model_id")
        proto = app.get("protocol_uri")

        # Prefer UWP activation for packaged Notepad & Calculator even if a stale cache entry had launch_method='exe'
        if app["app_id"] in ("notepad", "calculator") and aumid and "!" in aumid:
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

            # Bounded window discovery (up to 6.0s) so we never launch duplicates while waiting for a UWP handle
            verified_pids: List[int] = []
            verified_hwnd: Optional[int] = None
            window_title = ""
            for _ in range(20):  # up to 6.0s
                time.sleep(0.3)
                if proc_names:
                    procs = self.get_running_processes(proc_names)
                    if procs:
                        verified_pids = [p.pid for p in procs]
                hwnds = self._get_window_handles_for_app(app, pids=verified_pids or ([launched_pid] if launched_pid else None))
                if hwnds:
                    verified_hwnd = hwnds[0][0]
                    window_title = hwnds[0][1]
                    break
                if not proc_names and launched_pid and psutil.pid_exists(launched_pid):
                    verified_pids = [launched_pid]

            if verified_hwnd or verified_pids or attempt_method == "protocol":
                focused = False
                if focus and verified_hwnd and user32:
                    focused = self._force_foreground(verified_hwnd)
                self._last_opened_app_id = app["app_id"]
                self._last_opened_pids = verified_pids
                return {
                    "ok": True,
                    "status": "VERIFIED",
                    "already_running": False,
                    "reused": False,
                    "app": name,
                    "app_id": app["app_id"],
                    "aumid": aumid,
                    "launch_method": attempt_method,
                    "executable_path": exe,
                    "pids": verified_pids,
                    "hwnd": verified_hwnd,
                    "window_title": window_title,
                    "window_available": verified_hwnd is not None,
                    "foreground": focused,
                    "window_state": self.get_window_state(verified_hwnd) if verified_hwnd else {},
                    "message": f"{name} launched and verified running.",
                }
            last_err = f"{name} was initiated via {attempt_method} but running window could not be verified within 6.0s."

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
        hwnds = self._get_window_handles_for_app(app, pids=pids)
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
            "running": bool(procs or hwnds),
            "window_available": bool(hwnds),
            "window_count": len(hwnds),
            "hwnd": hwnds[0][0] if hwnds else None,
            "window_title": hwnds[0][1] if hwnds else "",
            "foreground": is_fg,
            "window_state": self.get_window_state(hwnds[0][0]) if hwnds else {},
            "interaction_supported": app["app_id"] in ("notepad", "calculator", "microsoft_edge", "google_chrome", "brave", "firefox"),
        }

    def close_last_opened(self) -> Dict[str, Any]:
        """Gracefully closes only the application most recently opened by JARVIS."""
        if not self._last_opened_app_id:
            return {"ok": False, "status": "FAILED", "error": "No recently opened application is tracked in this session."}
        return self.close_application(self._last_opened_app_id)

    def close_application(self, app_query: str, hwnd: Optional[int] = None, allow_force: bool = False) -> Dict[str, Any]:
        """Gracefully closes a registered application window via WM_CLOSE; verifies window closure without discarding unsaved data."""
        app = self.resolve_app(app_query)
        if not app:
            return {"ok": False, "status": "NOT_REGISTERED", "error": f"Application '{app_query}' is not registered."}
        proc_names = app.get("process_names") or []
        procs = self.get_running_processes(proc_names) if proc_names else []
        pids = [p.pid for p in procs]
        hwnds = self._get_window_handles_for_app(app, pids=pids)

        if hwnd is not None:
            target_hwnds = [(int(hwnd), self._get_window_title(int(hwnd)))]
        else:
            target_hwnds = hwnds

        if not target_hwnds and not procs:
            return {"ok": True, "status": "VERIFIED", "app": app["name"], "message": f"{app['name']} is not running."}

        if not target_hwnds and procs and allow_force:
            for p in procs:
                try:
                    p.terminate()
                except Exception:
                    pass
            time.sleep(0.6)
            still = self.get_running_processes(proc_names)
            return {
                "ok": not still,
                "status": "VERIFIED" if not still else "FAILED",
                "app": app["name"],
                "message": f"{app['name']} closed cleanly." if not still else f"{app['name']} still has {len(still)} process(es) running.",
            }

        if not target_hwnds:
            return {"ok": False, "status": "FAILED", "app": app["name"], "error": f"No visible window found to close for {app['name']}."}

        # Close ONLY the intended window first (never nuke all user instances unexpectedly)
        target_hwnd, target_title = target_hwnds[0]
        if user32:
            try:
                user32.PostMessageW(target_hwnd, WM_CLOSE, 0, 0)
            except Exception as exc:
                return {"ok": False, "status": "FAILED", "app": app["name"], "error": f"WM_CLOSE failed: {exc}"}

        # Wait up to 2.5s for graceful close (do not kill unsaved confirmation dialogs!)
        closed = False
        for _ in range(10):
            time.sleep(0.25)
            if not user32.IsWindow(target_hwnd) or not user32.IsWindowVisible(target_hwnd):
                closed = True
                break

        if not closed and allow_force:
            for p in procs:
                try:
                    p.terminate()
                except Exception:
                    pass
            time.sleep(0.6)
            closed = not user32.IsWindow(target_hwnd) or not user32.IsWindowVisible(target_hwnd)

        if closed:
            return {
                "ok": True,
                "status": "VERIFIED",
                "app": app["name"],
                "app_id": app["app_id"],
                "closed_hwnd": target_hwnd,
                "closed_title": target_title,
                "window_closed": True,
                "message": f"{app['name']} closed gracefully.",
            }
        return {
            "ok": False,
            "status": "PARTIAL",
            "app": app["name"],
            "app_id": app["app_id"],
            "hwnd": target_hwnd,
            "window_closed": False,
            "message": f"Sent close request to {app['name']} ({target_title}); window is still open (it may have an unsaved document or confirmation prompt).",
        }

    def close_active_window(self) -> Dict[str, Any]:
        """Gracefully sends WM_CLOSE to the currently active foreground window."""
        if not user32:
            return {"ok": False, "status": "FAILED", "error": "Win32 user32 unavailable."}
        hwnd = int(user32.GetForegroundWindow())
        if not hwnd:
            return {"ok": False, "status": "FAILED", "error": "No active foreground window."}
        title = self._get_window_title(hwnd)
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        for _ in range(8):
            time.sleep(0.25)
            if not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
                return {"ok": True, "status": "VERIFIED", "hwnd": hwnd, "title": title, "message": f"Closed active window '{title}'."}
        return {"ok": False, "status": "PARTIAL", "hwnd": hwnd, "title": title, "message": f"Sent close request to '{title}', still open."}

    def minimize_application(self, app_query: str, hwnd: Optional[int] = None) -> Dict[str, Any]:
        """Minimizes a registered app window and verifies IsIconic() == True."""
        app = self.resolve_app(app_query)
        if not app:
            return {"ok": False, "status": "NOT_REGISTERED", "error": f"Application '{app_query}' is not registered."}
        target_hwnd = hwnd
        target_title = ""
        if target_hwnd is None:
            hwnds = self._get_window_handles_for_app(app)
            if not hwnds:
                return {"ok": False, "status": "FAILED", "error": f"No visible window found for {app['name']}."}
            target_hwnd, target_title = hwnds[0]
        else:
            target_title = self._get_window_title(target_hwnd)
        if not user32:
            return {"ok": False, "status": "FAILED", "error": "Win32 user32 unavailable."}
        user32.ShowWindow(target_hwnd, SW_MINIMIZE)
        time.sleep(0.25)
        minimized = bool(user32.IsIconic(target_hwnd))
        return {
            "ok": minimized,
            "status": "VERIFIED" if minimized else "FAILED",
            "app": app["name"],
            "app_id": app["app_id"],
            "hwnd": target_hwnd,
            "window_title": target_title,
            "minimized": minimized,
            "window_state": self.get_window_state(target_hwnd),
            "message": f"{app['name']} minimized." if minimized else f"Could not verify {app['name']} minimized state.",
        }

    def maximize_application(self, app_query: str, hwnd: Optional[int] = None) -> Dict[str, Any]:
        """Maximizes a registered app window and verifies IsZoomed() == True."""
        app = self.resolve_app(app_query)
        if not app:
            return {"ok": False, "status": "NOT_REGISTERED", "error": f"Application '{app_query}' is not registered."}
        target_hwnd = hwnd
        target_title = ""
        if target_hwnd is None:
            hwnds = self._get_window_handles_for_app(app)
            if not hwnds:
                return {"ok": False, "status": "FAILED", "error": f"No visible window found for {app['name']}."}
            target_hwnd, target_title = hwnds[0]
        else:
            target_title = self._get_window_title(target_hwnd)
        if not user32:
            return {"ok": False, "status": "FAILED", "error": "Win32 user32 unavailable."}
        user32.ShowWindow(target_hwnd, SW_MAXIMIZE)
        time.sleep(0.25)
        maximized = bool(user32.IsZoomed(target_hwnd))
        return {
            "ok": maximized,
            "status": "VERIFIED" if maximized else "FAILED",
            "app": app["name"],
            "app_id": app["app_id"],
            "hwnd": target_hwnd,
            "window_title": target_title,
            "maximized": maximized,
            "window_state": self.get_window_state(target_hwnd),
            "message": f"{app['name']} maximized." if maximized else f"Could not verify {app['name']} maximized state.",
        }

    def restore_application(self, app_query: str, hwnd: Optional[int] = None, focus: bool = True) -> Dict[str, Any]:
        """Restores a minimized/maximized window and verifies it is no longer minimized."""
        app = self.resolve_app(app_query)
        if not app:
            return {"ok": False, "status": "NOT_REGISTERED", "error": f"Application '{app_query}' is not registered."}
        target_hwnd = hwnd
        target_title = ""
        if target_hwnd is None:
            hwnds = self._get_window_handles_for_app(app)
            if not hwnds:
                return {"ok": False, "status": "FAILED", "error": f"No visible window found for {app['name']}."}
            target_hwnd, target_title = hwnds[0]
        else:
            target_title = self._get_window_title(target_hwnd)
        if not user32:
            return {"ok": False, "status": "FAILED", "error": "Win32 user32 unavailable."}
        user32.ShowWindow(target_hwnd, SW_RESTORE)
        focused = self._force_foreground(target_hwnd) if focus else (int(user32.GetForegroundWindow()) == int(target_hwnd))
        time.sleep(0.2)
        st = self.get_window_state(target_hwnd)
        restored = st.get("exists", False) and not st.get("minimized", True)
        return {
            "ok": restored,
            "status": "VERIFIED" if restored else "FAILED",
            "app": app["name"],
            "app_id": app["app_id"],
            "hwnd": target_hwnd,
            "window_title": target_title,
            "minimized": st.get("minimized", False),
            "maximized": st.get("maximized", False),
            "foreground": focused,
            "window_state": st,
            "message": f"{app['name']} restored." if restored else f"Could not restore {app['name']}.",
        }

    def focus_application(self, app_query: str, hwnd: Optional[int] = None) -> Dict[str, Any]:
        app = self.resolve_app(app_query)
        if not app:
            return {"ok": False, "status": "NOT_REGISTERED", "error": f"Application '{app_query}' is not registered."}
        if hwnd is not None:
            target_hwnd = int(hwnd)
            title = self._get_window_title(target_hwnd)
        else:
            hwnds = self._get_window_handles_for_app(app)
            if not hwnds:
                return {"ok": False, "status": "FAILED", "error": f"No visible window found for {app['name']}."}
            target_hwnd, title = hwnds[0]
        if user32:
            focused = self._force_foreground(target_hwnd)
            st = self.get_window_state(target_hwnd)
            return {
                "ok": True,
                "status": "VERIFIED" if focused else "PARTIAL",
                "app": app["name"],
                "app_id": app["app_id"],
                "hwnd": target_hwnd,
                "window_title": title,
                "foreground": focused,
                "window_state": st,
                "message": f"Switched to {app['name']}." if focused else f"Restored {app['name']} window (foreground lock prevented focus).",
            }
        return {"ok": False, "status": "FAILED", "error": f"No visible window found for {app['name']}."}


app_registry = WindowsAppRegistry()
