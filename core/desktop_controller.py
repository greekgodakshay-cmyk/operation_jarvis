"""
Windows Desktop Control Execution Engine for Operation JARVIS.
Provides real operating-system execution for application management,
folder navigation, window management, and system utility control.
"""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple
import psutil

# Windows User32 and Kernel32 functions
user32 = ctypes.windll.user32 if sys.platform == "win32" else None
kernel32 = ctypes.windll.kernel32 if sys.platform == "win32" else None

SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_SHOWMINIMIZED = 2
SW_MAXIMIZE = 3
SW_SHOWNOACTIVATE = 4
SW_SHOW = 5
SW_MINIMIZE = 6
SW_SHOWMINNOACTIVE = 7
SW_SHOWNA = 8
SW_RESTORE = 9
WM_CLOSE = 0x0010

# Standard Known Windows Applications
APP_CATALOG = {
    "chrome": {
        "name": "Google Chrome",
        "aliases": ["chrome", "google chrome", "googlechrome", "browser"],
        "process_names": ["chrome.exe"],
        "launch_targets": [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
            "chrome.exe"
        ],
        "is_protocol": False
    },
    "calculator": {
        "name": "Calculator",
        "aliases": ["calculator", "calc", "calc.exe", "windows calculator"],
        "process_names": ["CalculatorApp.exe", "calc.exe", "Calculator.exe"],
        "launch_targets": ["calc.exe", "calc:"],
        "is_protocol": False
    },
    "vscode": {
        "name": "Visual Studio Code",
        "aliases": ["vscode", "code", "visual studio code", "vs code"],
        "process_names": ["Code.exe"],
        "launch_targets": [
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"),
            r"C:\Program Files\Microsoft VS Code\Code.exe",
            "code.cmd",
            "code"
        ],
        "is_protocol": False
    },
    "notepad": {
        "name": "Notepad",
        "aliases": ["notepad", "text editor", "windows notepad", "notepad.exe"],
        "process_names": ["Notepad.exe", "notepad.exe"],
        "launch_targets": [
            r"explorer.exe shell:AppsFolder\Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
            "notepad.exe"
        ],
        "is_protocol": False
    },
    "powershell": {
        "name": "PowerShell",
        "aliases": ["powershell", "powershell.exe", "posh", "windows powershell"],
        "process_names": ["powershell.exe", "pwsh.exe"],
        "launch_targets": ["powershell.exe"],
        "is_protocol": False,
        "new_window_command": ["cmd.exe", "/c", "start", "powershell.exe"]
    },
    "cmd": {
        "name": "Command Prompt",
        "aliases": ["cmd", "command prompt", "terminal", "cmd.exe"],
        "process_names": ["cmd.exe"],
        "launch_targets": ["cmd.exe"],
        "is_protocol": False,
        "new_window_command": ["cmd.exe", "/c", "start", "cmd.exe"]
    },
    "task manager": {
        "name": "Task Manager",
        "aliases": ["task manager", "taskmgr", "taskmgr.exe", "task manager utility"],
        "process_names": ["Taskmgr.exe", "taskmgr.exe"],
        "launch_targets": ["taskmgr.exe"],
        "is_protocol": False
    },
    "settings": {
        "name": "Windows Settings",
        "aliases": ["settings", "windows settings", "pc settings", "system settings"],
        "process_names": ["SystemSettings.exe"],
        "launch_targets": ["ms-settings:"],
        "is_protocol": True
    },
    "file explorer": {
        "name": "File Explorer",
        "aliases": ["file explorer", "explorer", "files", "windows explorer", "my computer"],
        "process_names": ["explorer.exe"],
        "launch_targets": ["explorer.exe"],
        "is_protocol": False
    },
    "edge": {
        "name": "Microsoft Edge",
        "aliases": ["edge", "msedge", "microsoft edge"],
        "process_names": ["msedge.exe"],
        "launch_targets": [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            "msedge.exe"
        ],
        "is_protocol": False
    }
}

class WindowsDesktopController:
    """
    Dedicated deterministic execution engine for real Windows desktop control.
    """
    def __init__(self):
        self.catalog = APP_CATALOG

    # --- 1. RESOLVER ---
    def resolve_app(self, name_or_alias: str) -> Optional[Dict[str, Any]]:
        clean = name_or_alias.strip().lower()
        # Direct match
        if clean in self.catalog:
            return self.catalog[clean]

        # Alias match
        for key, app_data in self.catalog.items():
            if clean == key.lower():
                return app_data
            for a in app_data.get("aliases", []):
                if clean == a.lower():
                    return app_data

        # Partial match
        for key, app_data in self.catalog.items():
            if clean in key or any(clean in a for a in app_data.get("aliases", [])):
                return app_data

        # Dynamic search in installed apps
        installed = self.find_installed_apps(filter_query=clean)
        if installed:
            top_hit = installed[0]
            return {
                "name": top_hit["name"],
                "aliases": [clean],
                "process_names": [Path(top_hit["path"]).name],
                "launch_targets": [top_hit["path"]],
                "is_protocol": False
            }

        return None

    def resolve_folder(self, folder_name: str) -> Optional[Path]:
        clean = folder_name.strip().lower()
        home = Path.home()

        if clean in ["downloads", "download", "my downloads"]:
            p = home / "Downloads"
            if p.exists():
                return p

        if clean in ["documents", "doc", "docs", "my documents"]:
            p = home / "Documents"
            if p.exists():
                return p
            p_onedrive = home / "OneDrive" / "Documents"
            if p_onedrive.exists():
                return p_onedrive

        if clean in ["desktop", "my desktop"]:
            p_onedrive = home / "OneDrive" / "Desktop"
            if p_onedrive.exists():
                return p_onedrive
            p = home / "Desktop"
            if p.exists():
                return p

        # Check if literal existing directory
        try:
            cand = Path(folder_name).resolve()
            if cand.exists() and cand.is_dir():
                return cand
        except Exception:
            pass

        return None

    # --- 2. PROCESS AND WINDOW INSPECTION ---
    def get_running_processes_by_names(self, names: List[str]) -> List[psutil.Process]:
        lower_names = [n.lower() for n in names]
        matches = []
        for p in psutil.process_iter(['pid', 'name', 'exe']):
            try:
                pname = p.info.get('name', '')
                if pname and pname.lower() in lower_names:
                    matches.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return matches

    def get_process_window_handles(self, pids: List[int]) -> List[Tuple[int, str]]:
        if not user32:
            return []

        pid_set = set(pids)
        hwnds = []

        def callback(hwnd, extra):
            lp_pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(lp_pid))
            if lp_pid.value in pid_set and user32.IsWindowVisible(hwnd):
                title_len = user32.GetWindowTextLengthW(hwnd)
                if title_len > 0:
                    buf = ctypes.create_unicode_buffer(title_len + 1)
                    user32.GetWindowTextW(hwnd, buf, title_len + 1)
                    title = buf.value.strip()
                    # Filter internal UI windows
                    if title and title not in ["Default IME", "MSCTFIME UI", "CiceroUIWndFrame"]:
                        hwnds.append((hwnd, title))
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(callback), 0)
        return hwnds

    # --- 3. EXECUTION ACTIONS ---
    def open_app(self, app_name: str) -> Dict[str, Any]:
        """
        Launches an application and verifies process or window creation.
        """
        app = self.resolve_app(app_name)
        if not app:
            msg = f"[FAILED] Application not found. No application was launched."
            return {"ok": False, "status": "FAILED", "message": msg, "output": msg}

        display_name = app["name"]
        print(f"[EXECUTING] Launching {display_name}...")

        # If already running and is single-instance like Chrome, focus existing window
        running_before = self.get_running_processes_by_names(app["process_names"])
        if running_before and app_name.lower() in ["chrome", "google chrome", "browser"]:
            # Focus existing window
            pids = [p.pid for p in running_before]
            hwnds = self.get_process_window_handles(pids)
            if hwnds:
                user32.ShowWindow(hwnds[0][0], SW_RESTORE)
                user32.SetForegroundWindow(hwnds[0][0])
                msg = f"[SUCCESS] {display_name} is running."
                return {"ok": True, "status": "SUCCESS", "message": msg, "output": msg, "pids": pids}

        # Launch mechanism
        launched = False
        target_path = None

        # Check special new-window command (e.g. powershell or cmd in standalone window)
        if "new_window_command" in app:
            try:
                subprocess.Popen(
                    app["new_window_command"],
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                    shell=True
                )
                launched = True
            except Exception as e:
                pass

        if not launched:
            for t in app["launch_targets"]:
                if app.get("is_protocol"):
                    try:
                        os.startfile(t)
                        launched = True
                        target_path = t
                        break
                    except Exception:
                        continue
                else:
                    resolved_bin = t if os.path.isabs(t) and os.path.exists(t) else shutil_which(t)
                    if resolved_bin and os.path.exists(resolved_bin):
                        try:
                            subprocess.Popen(
                                [resolved_bin],
                                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                                close_fds=True
                            )
                            launched = True
                            target_path = resolved_bin
                            break
                        except Exception:
                            continue

        if not launched:
            # Fallback to os.startfile on first target
            try:
                os.startfile(app["launch_targets"][0])
                launched = True
            except Exception as e:
                msg = f"[FAILED] Failed to launch {display_name}: {e}"
                return {"ok": False, "status": "FAILED", "message": msg, "output": msg}

        # Verification step: Wait and verify process creation
        verified = False
        for _ in range(12):  # up to 3.6s
            time.sleep(0.3)
            current_procs = self.get_running_processes_by_names(app["process_names"])
            if current_procs:
                verified = True
                break

        if verified:
            msg = f"[SUCCESS] {display_name} is running."
            return {"ok": True, "status": "SUCCESS", "message": msg, "output": msg}
        else:
            # If protocol-based (like settings), startfile succeeded without error
            if app.get("is_protocol"):
                msg = f"[SUCCESS] {display_name} opened."
                return {"ok": True, "status": "SUCCESS", "message": msg, "output": msg}
            msg = f"[FAILED] {display_name} was initiated but running process could not be verified."
            return {"ok": False, "status": "FAILED", "message": msg, "output": msg}

    def close_app(self, app_name: str) -> Dict[str, Any]:
        """
        Gracefully closes the application first, then uses controlled termination.
        Never terminates unrelated processes.
        """
        app = self.resolve_app(app_name)
        if not app:
            msg = f"[FAILED] Application '{app_name}' not found."
            return {"ok": False, "status": "FAILED", "message": msg, "output": msg}

        display_name = app["name"]
        print(f"[EXECUTING] Closing {display_name}...")

        target_procs = self.get_running_processes_by_names(app["process_names"])
        if not target_procs:
            msg = f"[SUCCESS] {display_name} is not running."
            return {"ok": True, "status": "SUCCESS", "message": msg, "output": msg}

        # 1. Graceful close: Post WM_CLOSE to main windows
        pids = [p.pid for p in target_procs]
        hwnds = self.get_process_window_handles(pids)
        if user32 and hwnds:
            for hwnd, _ in hwnds:
                try:
                    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                except Exception:
                    pass

        # 2. Process graceful termination
        for p in target_procs:
            try:
                p.terminate()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        # Wait up to 2 seconds for graceful exit
        time.sleep(1.0)
        remaining = self.get_running_processes_by_names(app["process_names"])

        # 3. Controlled force kill only if graceful failed
        if remaining:
            for p in remaining:
                try:
                    p.kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            time.sleep(0.5)
            remaining = self.get_running_processes_by_names(app["process_names"])

        if not remaining:
            msg = f"[SUCCESS] {display_name} closed."
            return {"ok": True, "status": "SUCCESS", "message": msg, "output": msg}
        else:
            msg = f"[FAILED] {display_name} refused to close. {len(remaining)} processes remain."
            return {"ok": False, "status": "FAILED", "message": msg, "output": msg}

    def restart_app(self, app_name: str) -> Dict[str, Any]:
        """Restarts an application cleanly."""
        c_res = self.close_app(app_name)
        time.sleep(1.0)
        o_res = self.open_app(app_name)
        combined_output = f"{c_res.get('output', '')}\n{o_res.get('output', '')}".strip()
        return {
            "ok": o_res.get("ok", False),
            "status": o_res.get("status"),
            "message": o_res.get("message"),
            "output": combined_output
        }

    def open_folder(self, folder_name_or_path: str) -> Dict[str, Any]:
        """Opens a folder in Windows File Explorer."""
        target = self.resolve_folder(folder_name_or_path)
        if not target or not target.exists():
            msg = f"[FAILED] Folder not found: {folder_name_or_path}"
            return {"ok": False, "status": "FAILED", "message": msg, "output": msg}

        print(f"[EXECUTING] Opening {target.name or str(target)} in File Explorer...")
        try:
            os.startfile(str(target))
            time.sleep(0.5)
            msg = f"[SUCCESS] Opened folder: {target}"
            return {"ok": True, "status": "SUCCESS", "message": msg, "output": msg, "path": str(target)}
        except Exception as e:
            msg = f"[FAILED] Could not open folder: {e}"
            return {"ok": False, "status": "FAILED", "message": msg, "output": msg}

    def window_action(self, action: str, app_name: str) -> Dict[str, Any]:
        """
        Controls window state (focus, minimize, maximize, restore) on actual application windows.
        """
        app = self.resolve_app(app_name)
        if not app:
            msg = f"[FAILED] Application '{app_name}' not found."
            return {"ok": False, "status": "FAILED", "message": msg, "output": msg}

        display_name = app["name"]
        print(f"[EXECUTING] {action.capitalize()}ing {display_name} window...")

        running = self.get_running_processes_by_names(app["process_names"])
        if not running:
            msg = f"[FAILED] Cannot {action} {display_name}: application is not running."
            return {"ok": False, "status": "FAILED", "message": msg, "output": msg}

        pids = [p.pid for p in running]
        hwnds = self.get_process_window_handles(pids)

        if not hwnds:
            # Fallback for background GUI processes: check PowerShell AppActivate
            if action.lower() == "focus":
                try:
                    subprocess.run(
                        ["powershell", "-Command", f"$ws = New-Object -ComObject WScript.Shell; $ws.AppActivate({pids[0]})"],
                        timeout=5,
                        capture_output=True
                    )
                    msg = f"[SUCCESS] {display_name} window focused."
                    return {"ok": True, "status": "SUCCESS", "message": msg, "output": msg}
                except Exception:
                    pass
            msg = f"[FAILED] No visible window found for {display_name}."
            return {"ok": False, "status": "FAILED", "message": msg, "output": msg}

        hwnd, title = hwnds[0]
        act_lower = action.lower()

        if act_lower in ["focus", "activate", "front"]:
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
            msg = f"[SUCCESS] {display_name} window focused."
        elif act_lower in ["minimize", "min"]:
            user32.ShowWindow(hwnd, SW_MINIMIZE)
            msg = f"[SUCCESS] {display_name} window minimized."
        elif act_lower in ["maximize", "max"]:
            user32.ShowWindow(hwnd, SW_MAXIMIZE)
            msg = f"[SUCCESS] {display_name} window maximized."
        elif act_lower in ["restore", "unminimize"]:
            user32.ShowWindow(hwnd, SW_RESTORE)
            msg = f"[SUCCESS] {display_name} window restored."
        else:
            msg = f"[FAILED] Unknown window action '{action}'."
            return {"ok": False, "status": "FAILED", "message": msg, "output": msg}

        return {"ok": True, "status": "SUCCESS", "message": msg, "output": msg}

    def list_running_apps(self) -> Dict[str, Any]:
        """Lists active running user applications."""
        print("[EXECUTING] Scanning running applications...")
        apps = []
        seen = set()

        for p in psutil.process_iter(['pid', 'name', 'exe']):
            try:
                name = p.info.get('name')
                if not name or name.lower() in seen:
                    continue
                # Filter for user/desktop interactive applications
                lower_name = name.lower()
                is_catalog = any(lower_name in [pn.lower() for pn in c["process_names"]] for c in self.catalog.values())
                is_gui_prefix = any(lower_name.startswith(pfx) for pfx in [
                    "chrome", "code", "calc", "notepad", "explorer", "msedge",
                    "windowsterminal", "powershell", "cmd", "taskmgr", "discord", "spotify", "slack", "steam"
                ])
                if is_catalog or is_gui_prefix:
                    seen.add(lower_name)
                    apps.append({
                        "name": name,
                        "pid": p.info['pid'],
                        "exe": p.info.get('exe', '')
                    })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        lines = [f"• {a['name']} (PID: {a['pid']})" for a in apps]
        output_text = f"[SUCCESS] Running Applications ({len(apps)}):\n" + "\n".join(lines)
        return {
            "ok": True,
            "status": "SUCCESS",
            "count": len(apps),
            "apps": apps,
            "output": output_text
        }

    def find_installed_apps(self, filter_query: Optional[str] = None) -> List[Dict[str, str]]:
        """Scans Windows Start Menu shortcuts and Program Files to resolve installed apps."""
        results = []
        seen_names = set()

        scan_dirs = [
            Path(r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs"),
            Path.home() / r"AppData\Roaming\Microsoft\Windows\Start Menu\Programs",
            Path(r"C:\Program Files"),
            Path(r"C:\Program Files (x86)")
        ]

        query = filter_query.lower() if filter_query else ""

        for base in scan_dirs:
            if not base.exists():
                continue
            try:
                for root, dirs, files in os.walk(base):
                    for f in files:
                        lower_f = f.lower()
                        if lower_f.endswith((".lnk", ".exe")):
                            stem = Path(f).stem
                            clean_stem = re.sub(r"\s+", " ", stem).strip()
                            if query and query not in clean_stem.lower():
                                continue
                            if clean_stem.lower() not in seen_names:
                                seen_names.add(clean_stem.lower())
                                full_path = os.path.join(root, f)
                                results.append({
                                    "name": clean_stem,
                                    "path": full_path
                                })
                                if len(results) >= 50:
                                    break
                    if len(results) >= 50:
                        break
            except Exception:
                pass

        return results

    # --- 4. COMMAND DISPATCHER ---
    def execute_cli_command(self, raw_command: str) -> Dict[str, Any]:
        """
        Parses and executes a natural desktop CLI command.
        Example: 'open chrome', 'close calculator', 'focus chrome', 'open downloads'
        """
        cmd = raw_command.strip()
        lower = cmd.lower()

        # 1. Application Management
        m_open = re.match(r"^(?:open|launch|start|run)\s+(?:game\s+)?(.+)$", lower)
        if m_open:
            target = m_open.group(1).strip()
            # Check if folder first
            folder_match = self.resolve_folder(target)
            if folder_match:
                return self.open_folder(target)
            return self.open_app(target)

        m_close = re.match(r"^(?:close|shut\s*down|terminate|kill|exit|quit)\s+(?:game\s+)?(.+)$", lower)
        if m_close:
            target = m_close.group(1).strip()
            return self.close_app(target)

        m_restart = re.match(r"^(?:restart|relaunch)\s+(.+)$", lower)
        if m_restart:
            target = m_restart.group(1).strip()
            return self.restart_app(target)

        # 2. Window Management
        m_win = re.match(r"^(focus|minimize|maximize|restore)\s+(.+)$", lower)
        if m_win:
            action = m_win.group(1)
            target = m_win.group(2).strip()
            return self.window_action(action, target)

        # 3. List / Find commands
        if any(lower == phrase for phrase in ["list running apps", "list apps", "running apps", "list running"]):
            return self.list_running_apps()

        if any(lower.startswith(phrase) for phrase in ["find installed apps", "find apps", "search apps"]):
            parts = lower.split(maxsplit=3)
            q = parts[-1] if len(parts) > 2 and parts[-1] not in ["apps", "installed apps"] else ""
            apps = self.find_installed_apps(filter_query=q)
            lines = [f"• {a['name']} ({a['path']})" for a in apps[:20]]
            out = f"[SUCCESS] Found {len(apps)} installed applications:\n" + "\n".join(lines)
            return {"ok": True, "status": "SUCCESS", "apps": apps, "output": out}

        # Unknown action
        msg = f"[FAILED] Command not recognized: '{cmd}'. Try 'open chrome', 'close calculator', 'list running apps'."
        return {"ok": False, "status": "FAILED", "message": msg, "output": msg}

    # =========================================================================
    # Verified Desktop UI Interaction, Calculator & Notepad Execution (v5.0)
    # =========================================================================

    def _get_clipboard_text(self) -> Optional[str]:
        if sys.platform != "win32":
            return None
        try:
            r = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", "Get-Clipboard -Raw -ErrorAction SilentlyContinue"],
                capture_output=True, text=True, timeout=4,
            )
            return r.stdout if r.returncode == 0 else None
        except Exception:
            return None

    def _set_clipboard_text(self, text: str) -> bool:
        if sys.platform != "win32":
            return False
        try:
            r = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", "[Console]::InputEncoding=[System.Text.Encoding]::UTF8; $t=[Console]::In.ReadToEnd(); Set-Clipboard -Value $t"],
                input=text, capture_output=True, text=True, encoding="utf-8", timeout=4,
            )
            return r.returncode == 0
        except Exception:
            return False

    def _build_sendinput_types(self):
        INPUT_KEYBOARD = 1
        KEYEVENTF_KEYUP = 0x0002
        KEYEVENTF_UNICODE = 0x0004
        ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", wintypes.LONG),
                ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR),
            ]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR),
            ]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [
                ("uMsg", wintypes.DWORD),
                ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD),
            ]

        class _INPUT_UNION(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("_u",)
            _fields_ = [("type", wintypes.DWORD), ("_u", _INPUT_UNION)]

        return INPUT, KEYBDINPUT, INPUT_KEYBOARD, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE

    def focus_and_verify(self, hwnd: int, retries: int = 3) -> bool:
        """Restores hwnd and verifies GetForegroundWindow() == hwnd before any input."""
        if not user32 or not hwnd:
            return False
        for _ in range(retries):
            try:
                user32.ShowWindow(hwnd, SW_RESTORE)
                user32.SetForegroundWindow(hwnd)
                if user32.GetForegroundWindow() == hwnd:
                    return True
                fg = user32.GetForegroundWindow()
                cur_tid = kernel32.GetCurrentThreadId()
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
                time.sleep(0.1)
                if user32.GetForegroundWindow() == hwnd:
                    return True
            except Exception:
                pass
        return user32.GetForegroundWindow() == hwnd

    def send_vk_verified(self, hwnd: int, vk: int, mods: Optional[List[int]] = None) -> Dict[str, Any]:
        """Dispatches a single virtual key / hotkey ONLY while hwnd is the verified foreground window."""
        if not user32:
            return {"ok": False, "error": "Win32 user32 unavailable."}
        if not self.focus_and_verify(hwnd):
            return {"ok": False, "wrong_window_prevented": True, "error": "Target window could not be focused; aborted input."}
        INPUT, KEYBDINPUT, INPUT_KEYBOARD, KEYEVENTF_KEYUP, _ = self._build_sendinput_types()
        mods = mods or []
        seq = []
        for m in mods:
            seq.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=m, wScan=0, dwFlags=0, time=0, dwExtraInfo=0)))
        seq.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=0, time=0, dwExtraInfo=0)))
        seq.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)))
        for m in reversed(mods):
            seq.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=m, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)))
        if user32.GetForegroundWindow() != hwnd:
            return {"ok": False, "wrong_window_prevented": True, "error": "Foreground focus changed before keystroke."}
        arr = (INPUT * len(seq))(*seq)
        sent = user32.SendInput(len(seq), arr, ctypes.sizeof(INPUT))
        return {"ok": sent == len(seq), "sent": sent, "expected": len(seq)}

    def send_unicode_text_verified(self, hwnd: int, text: str, char_delay_ms: int = 15) -> Dict[str, Any]:
        """
        Types Unicode text into hwnd one code unit at a time (avoids Win11 Notepad VK_PACKET burst bug),
        strictly aborting immediately if foreground focus leaves hwnd.
        """
        if not user32:
            return {"ok": False, "error": "Win32 user32 unavailable."}
        # Security guardrail: block destructive shell-injection patterns in synthetic typing
        try:
            from security.injection_guard import injection_guard
            if injection_guard.scan_for_injection(text):
                return {"ok": False, "policy_denied": True, "error": "Text rejected by prompt-injection security policy."}
        except Exception:
            pass
        if not self.focus_and_verify(hwnd):
            return {"ok": False, "wrong_window_prevented": True, "error": "Target window could not be focused; aborted typing."}

        INPUT, KEYBDINPUT, INPUT_KEYBOARD, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = self._build_sendinput_types()
        VK_RETURN = 0x0D
        delay_s = max(0.0, char_delay_ms / 1000.0)
        utf16 = text.replace("\r\n", "\n").replace("\r", "\n")
        typed_chars = 0
        for ch in utf16:
            if user32.GetForegroundWindow() != hwnd:
                return {
                    "ok": False,
                    "wrong_window_prevented": True,
                    "typed_chars": typed_chars,
                    "error": f"Focus changed away from target window after {typed_chars} chars; typing paused safely.",
                }
            if ch == "\n":
                arr = (INPUT * 2)(
                    INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_RETURN, wScan=0, dwFlags=0, time=0, dwExtraInfo=0)),
                    INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=VK_RETURN, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)),
                )
                user32.SendInput(2, arr, ctypes.sizeof(INPUT))
            else:
                # Encode to UTF-16 code units so surrogate pairs / emoji work safely
                raw_u16 = ch.encode("utf-16-le")
                for i in range(0, len(raw_u16), 2):
                    code_unit = int.from_bytes(raw_u16[i:i+2], "little")
                    arr = (INPUT * 2)(
                        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=0, wScan=code_unit, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)),
                        INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=0, wScan=code_unit, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)),
                    )
                    user32.SendInput(2, arr, ctypes.sizeof(INPUT))
            typed_chars += 1
            if delay_s > 0:
                time.sleep(delay_s)

        return {"ok": True, "typed_chars": typed_chars}

    def read_uia_text(self, hwnd: int, automation_id: Optional[str] = None, timeout: int = 8) -> Dict[str, Any]:
        """Reads visible text from a window via Windows UI Automation (semantic, coordinate-free)."""
        if sys.platform != "win32" or not hwnd:
            return {"ok": False, "error": "Invalid hwnd or non-Windows platform."}
        aid_esc = (automation_id or "").replace("'", "''")
        ps = (
            "Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes; "
            f"$el = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]{int(hwnd)}); "
            "if (-not $el) { exit 2 }; "
        )
        if aid_esc:
            ps += (
                f"$cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, '{aid_esc}'); "
                "$hit = $el.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond); "
                "if (-not $hit) { exit 3 }; "
                "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
                "Write-Output $hit.Current.Name"
            )
        else:
            ps += (
                "$docCond = New-Object System.Windows.Automation.OrCondition("
                "(New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document)),"
                "(New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit))"
                "); "
                "$hit = $el.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $docCond); "
                "if (-not $hit) { exit 3 }; "
                "$txt = ''; "
                "$tp = $null; "
                "if ($hit.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$tp)) { $txt = $tp.DocumentRange.GetText(-1) } "
                "else { $vp = $null; if ($hit.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) { $txt = $vp.Current.Value } else { $txt = $hit.Current.Name } }; "
                "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
                "Write-Output $txt"
            )
        try:
            r = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", ps],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            )
            if r.returncode == 0:
                return {"ok": True, "text": r.stdout.rstrip("\r\n")}
            return {"ok": False, "error": f"UIA readback exited {r.returncode}: {r.stderr.strip()}"}
        except Exception as exc:
            return {"ok": False, "error": f"UIA readback failed: {exc}"}

    @staticmethod
    def parse_natural_math(expression: str) -> Tuple[Optional[str], Optional[float], Optional[str]]:
        """
        Safely parses natural-language arithmetic expressions (NO eval!) into (calc_keys, numeric_result, error).
        Supports: into, times, multiplied by, x, plus, minus, divided by, over, percentage / % of.
        """
        import ast
        import operator

        raw = (expression or "").strip().lower()
        raw = raw.rstrip("?.! ")
        raw = re.sub(r"^(?:calculate|compute|what\s+is|solve|evaluate)\s+", "", raw).strip()
        # Handle "X percent of Y" / "X% of Y"
        m_pct = re.match(r"^(\d+(?:\.\d+)?)\s*(?:percent|percentage|%)\s+of\s+(\d+(?:\.\d+)?)$", raw)
        if m_pct:
            a, b = float(m_pct.group(1)), float(m_pct.group(2))
            return f"{a}*{b}/100", (a * b) / 100.0, None

        s = raw
        s = re.sub(r"\bmultiplied\s+by\b", "*", s)
        s = re.sub(r"\bdivided\s+by\b", "/", s)
        s = re.sub(r"\binto\b|\btimes\b|\bby\b", "*", s)
        s = re.sub(r"\bplus\b|\badd(?:ed\s+to)?\b", "+", s)
        s = re.sub(r"\bminus\b|\bsubtract\b", "-", s)
        s = re.sub(r"\bover\b", "/", s)
        s = s.replace("×", "*").replace("÷", "/").replace("−", "-")
        s = re.sub(r"(?<=\d)\s*x\s*(?=\d)", "*", s)
        s = re.sub(r"\s+", "", s)
        if not re.match(r"^[0-9+\-*/().]+$", s):
            return None, None, f"Unsupported arithmetic expression: '{expression}'"

        ops = {
            ast.Add: operator.add,
            ast.Sub: operator.sub,
            ast.Mult: operator.mul,
            ast.Div: operator.truediv,
            ast.USub: operator.neg,
            ast.UAdd: operator.pos,
        }

        def _eval_node(node):
            if isinstance(node, ast.Expression):
                return _eval_node(node.body)
            if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
                return float(node.value)
            if isinstance(node, ast.BinOp) and type(node.op) in ops:
                right = _eval_node(node.right)
                if isinstance(node.op, ast.Div) and right == 0:
                    raise ZeroDivisionError("Division by zero")
                return ops[type(node.op)](_eval_node(node.left), right)
            if isinstance(node, ast.UnaryOp) and type(node.op) in ops:
                return ops[type(node.op)](_eval_node(node.operand))
            raise ValueError("Disallowed AST node")

        try:
            tree = ast.parse(s, mode="eval")
            val = _eval_node(tree)
            return s, val, None
        except Exception as exc:
            return None, None, f"Failed to parse '{expression}': {exc}"

    def _find_app_hwnd_exact(self, app_id: str) -> Optional[int]:
        """Finds a usable top-level window handle for a registered app."""
        from core.app_registry import app_registry
        app = app_registry.resolve_app(app_id)
        if not app:
            return None
        procs = app_registry.get_running_processes(app.get("process_names") or [])
        if not procs:
            return None
        hwnds = app_registry.get_window_handles([p.pid for p in procs])
        return hwnds[0][0] if hwnds else None

    def calculator_execute(self, expression: str, reuse_existing: bool = True) -> Dict[str, Any]:
        """Opens/reuses Windows Calculator, enters expression, verifies displayed result via UIA (fallback Ctrl+C)."""
        from core.app_registry import app_registry

        calc_keys, expected, err = self.parse_natural_math(expression)
        if err or calc_keys is None or expected is None:
            return {"ok": False, "status": "FAILED", "error": err or "Invalid math expression."}

        launch_res = app_registry.open_application("calculator", reuse_existing=reuse_existing, focus=True)
        if not launch_res.get("ok"):
            return {"ok": False, "status": "FAILED", "error": launch_res.get("error", "Could not launch Calculator.")}

        hwnd = launch_res.get("hwnd") or self._find_app_hwnd_exact("calculator")
        if not hwnd:
            return {"ok": False, "status": "FAILED", "error": "Calculator launched but no usable window handle found."}

        if not self.focus_and_verify(hwnd):
            return {"ok": False, "status": "FAILED", "wrong_window_prevented": True, "error": "Could not verify Calculator foreground focus."}

        time.sleep(0.35)
        VK_ESCAPE = 0x1B
        VK_RETURN = 0x0D
        VK_CONTROL = 0x11
        VK_C = 0x43

        # Clear existing expression with Escape
        self.send_vk_verified(hwnd, VK_ESCAPE)
        time.sleep(0.1)

        type_res = self.send_unicode_text_verified(hwnd, calc_keys, char_delay_ms=25)
        if not type_res.get("ok"):
            return {"ok": False, "status": "FAILED", **type_res}
        time.sleep(0.12)
        self.send_vk_verified(hwnd, VK_RETURN)
        time.sleep(0.35)

        # Read back actual displayed result via semantic UIA (AutomationId='CalculatorResults')
        displayed_raw = ""
        read_method = "none"
        uia = self.read_uia_text(hwnd, automation_id="CalculatorResults", timeout=8)
        if uia.get("ok") and uia.get("text"):
            displayed_raw = uia["text"].strip()
            read_method = "uia"
        else:
            # Fallback: Ctrl+C with clipboard save/restore
            prev_clip = self._get_clipboard_text()
            self.send_vk_verified(hwnd, VK_C, mods=[VK_CONTROL])
            time.sleep(0.15)
            copied = (self._get_clipboard_text() or "").strip()
            if prev_clip is not None:
                self._set_clipboard_text(prev_clip)
            if copied:
                displayed_raw = copied
                read_method = "clipboard"

        # Parse numeric value from "Display is 4,800"
        digits_match = re.search(r"-?\d[\d,]*(?:\.\d+)?", displayed_raw)
        observed_num: Optional[float] = None
        if digits_match:
            try:
                observed_num = float(digits_match.group(0).replace(",", ""))
            except ValueError:
                pass

        expected_str = str(int(expected)) if expected.is_integer() else f"{expected:.6g}"
        verified = observed_num is not None and abs(observed_num - expected) < 1e-6

        return {
            "ok": verified,
            "status": "VERIFIED" if verified else "UNVERIFIED",
            "app": "Calculator",
            "hwnd": hwnd,
            "reused_existing": bool(launch_res.get("already_running")),
            "expression_input": expression,
            "expression_sent": calc_keys,
            "expected_result": expected_str,
            "displayed_raw": displayed_raw,
            "observed_result": (str(int(observed_num)) if observed_num is not None and observed_num.is_integer() else (str(observed_num) if observed_num is not None else "")),
            "readback_method": read_method,
            "message": (
                f"Calculator executed {calc_keys} and displays {expected_str}."
                if verified
                else f"Calculator ran {calc_keys} (expected {expected_str}, observed '{displayed_raw}')."
            ),
        }

    def notepad_write_text(
        self,
        text: str,
        append: bool = False,
        reuse_existing: bool = True,
        new_document: bool = False,
    ) -> Dict[str, Any]:
        """Opens/reuses Notepad, optionally opens a fresh unsaved tab, inserts text safely, and verifies via readback."""
        from core.app_registry import app_registry

        if not text:
            return {"ok": False, "status": "FAILED", "error": "Text to insert cannot be empty."}

        launch_res = app_registry.open_application("notepad", reuse_existing=reuse_existing, focus=True)
        if not launch_res.get("ok"):
            return {"ok": False, "status": "FAILED", "error": launch_res.get("error", "Could not launch Notepad.")}

        hwnd = launch_res.get("hwnd") or self._find_app_hwnd_exact("notepad")
        if not hwnd:
            return {"ok": False, "status": "FAILED", "error": "Notepad launched but no usable window handle found."}

        if not self.focus_and_verify(hwnd):
            return {"ok": False, "status": "FAILED", "wrong_window_prevented": True, "error": "Could not verify Notepad foreground focus."}

        time.sleep(0.45)
        VK_CONTROL = 0x11
        VK_N = 0x4E
        VK_END = 0x23
        VK_A = 0x41
        VK_C = 0x43
        VK_V = 0x56

        # Protect existing user documents: open a new unsaved tab when requested or if reused & not appending
        if new_document or (not append and launch_res.get("already_running")):
            self.send_vk_verified(hwnd, VK_N, mods=[VK_CONTROL])
            time.sleep(0.35)
        elif append:
            self.send_vk_verified(hwnd, VK_END, mods=[VK_CONTROL])
            time.sleep(0.1)

        # For short/medium text, use verified char-by-char Unicode SendInput (15ms pacing prevents Win11 Notepad drops).
        # For very long paragraphs (>300 chars), use clipboard paste with backup & restore for speed and fidelity.
        if len(text) > 300:
            prev_clip = self._get_clipboard_text()
            try:
                if not self._set_clipboard_text(text):
                    return {"ok": False, "status": "FAILED", "error": "Failed to stage text on clipboard."}
                paste_res = self.send_vk_verified(hwnd, VK_V, mods=[VK_CONTROL])
                time.sleep(0.25)
                if not paste_res.get("ok"):
                    return {"ok": False, "status": "FAILED", **paste_res}
                insert_method = "clipboard_paste"
            finally:
                if prev_clip is not None:
                    self._set_clipboard_text(prev_clip)
        else:
            type_res = self.send_unicode_text_verified(hwnd, text, char_delay_ms=15)
            if not type_res.get("ok"):
                return {"ok": False, "status": "FAILED", **type_res}
            insert_method = "sendinput_unicode"

        time.sleep(0.25)
        # Verify inserted text via semantic UIA readback (fallback Ctrl+A, Ctrl+C with clipboard restore)
        readback_text = ""
        read_method = "none"
        uia = self.read_uia_text(hwnd, automation_id=None, timeout=8)
        if uia.get("ok") and uia.get("text"):
            readback_text = uia["text"]
            read_method = "uia"
        else:
            prev_clip = self._get_clipboard_text()
            try:
                self.send_vk_verified(hwnd, VK_A, mods=[VK_CONTROL])
                time.sleep(0.1)
                self.send_vk_verified(hwnd, VK_C, mods=[VK_CONTROL])
                time.sleep(0.15)
                readback_text = self._get_clipboard_text() or ""
                read_method = "clipboard"
            finally:
                if prev_clip is not None:
                    self._set_clipboard_text(prev_clip)

        norm_expected = " ".join(text.split())
        norm_observed = " ".join(readback_text.split())
        verified = bool(norm_expected) and norm_expected in norm_observed

        return {
            "ok": verified,
            "status": "VERIFIED" if verified else "UNVERIFIED",
            "app": "Notepad",
            "hwnd": hwnd,
            "insert_method": insert_method,
            "readback_method": read_method,
            "expected_preview": text[:160],
            "observed_preview": readback_text[:200],
            "message": (
                f"Inserted and verified text in Notepad ({insert_method}, {read_method} readback)."
                if verified
                else f"Text dispatched to Notepad via {insert_method}, but exact readback could not be confirmed."
            ),
        }


def shutil_which(cmd: str) -> Optional[str]:
    import shutil
    return shutil.which(cmd)

desktop_controller = WindowsDesktopController()
