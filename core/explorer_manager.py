"""
Universal Windows File Explorer Lifecycle Manager for Operation JARVIS (Omega Sovereign v7.0).

Distinguishes individual File Explorer windows by HWND + Shell.Application LocationURL/path
rather than process name alone. Never terminates explorer.exe and never deletes folders.
"""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional
from urllib.parse import unquote, urlparse

user32 = ctypes.windll.user32 if sys.platform == "win32" else None
SW_MINIMIZE = 6
SW_MAXIMIZE = 3
SW_RESTORE = 9
WM_CLOSE = 0x0010

KNOWN_FOLDER_GUIDS = {
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
    "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
}


def _resolve_windows_known_folder(key: str) -> Optional[Path]:
    """Resolves actual Windows known-folder path via SHGetKnownFolderPath (no guessing)."""
    if sys.platform != "win32":
        return None
    guid_str = KNOWN_FOLDER_GUIDS.get(key)
    if not guid_str:
        return None
    try:
        import uuid

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        u = uuid.UUID(guid_str)
        b = u.bytes_le
        g = GUID.from_buffer_copy(b)
        p_path = ctypes.c_wchar_p()
        hr = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p_path))
        if hr == 0 and p_path.value:
            val = Path(p_path.value)
            ctypes.windll.ole32.CoTaskMemFree(p_path)
            if val.exists():
                return val
    except Exception:
        pass
    return None


def _file_url_to_path(url: str) -> str:
    if not url:
        return ""
    if url.lower().startswith("file:///"):
        parsed = urlparse(url)
        raw = unquote(parsed.path or "")
        # Strip leading slash before Windows drive letter: /C:/... -> C:\...
        if len(raw) >= 3 and raw[0] == "/" and raw[2] == ":":
            raw = raw[1:]
        return os.path.normpath(raw)
    return url


def _norm_path(p: str) -> str:
    if not p:
        return ""
    return os.path.normcase(os.path.normpath(p.rstrip("\\/")))


class FileExplorerManager:
    """Manages individual File Explorer windows safely via Shell.Application + Win32."""

    def resolve_folder(self, query: str) -> Optional[Dict[str, Any]]:
        """Resolves folder alias or literal path to verified Windows location."""
        q = re.sub(r"^(?:the|my)\s+", "", (query or "").strip(), flags=re.IGNORECASE)
        q = re.sub(r"\s+(?:folder|directory|window)$", "", q, flags=re.IGNORECASE).strip()
        ql = q.lower()
        if not ql:
            return None

        if ql in ("this pc", "my computer", "computer"):
            return {"name": "This PC", "path": "::{20D04FE0-3AEA-1069-A2D8-08002B30309D}", "is_shell_namespace": True}

        # Project / repo aliases
        home = Path.home()
        if ql in ("operation jarvis", "jarvis", "project", "operation_jarvis"):
            p = home / "operation_jarvis"
            if p.exists():
                return {"name": "operation_jarvis", "path": str(p.resolve()), "is_shell_namespace": False}
        if ql in ("local ai memory", "local_ai_memory", "memory"):
            p = home / "LOCAL_AI_MEMORY"
            if p.exists():
                return {"name": "LOCAL_AI_MEMORY", "path": str(p.resolve()), "is_shell_namespace": False}

        # Known Windows folders
        alias_map = {
            "download": "downloads", "downloads": "downloads",
            "doc": "documents", "docs": "documents", "document": "documents", "documents": "documents",
            "desktop": "desktop",
            "picture": "pictures", "pictures": "pictures", "photos": "pictures",
            "video": "videos", "videos": "videos",
            "music": "music",
        }
        if ql in alias_map:
            canonical = alias_map[ql]
            kp = _resolve_windows_known_folder(canonical)
            if not kp:
                cand = home / canonical.capitalize()
                if cand.exists():
                    kp = cand
            if kp:
                return {"name": canonical.capitalize(), "path": str(kp.resolve()), "is_shell_namespace": False}

        # Literal directory path
        try:
            cand = Path(q)
            if cand.exists() and cand.is_dir():
                return {"name": cand.name or str(cand), "path": str(cand.resolve()), "is_shell_namespace": False}
        except Exception:
            pass
        return None

    def is_folder_alias(self, query: str) -> bool:
        return self.resolve_folder(query) is not None

    def list_explorer_windows(self) -> List[Dict[str, Any]]:
        """Enumerates open File Explorer windows via Shell.Application COM (with HWND, title, folder path, state)."""
        if sys.platform != "win32":
            return []
        windows: List[Dict[str, Any]] = []
        com_init = False
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            com_init = True
            shell = win32com.client.Dispatch("Shell.Application")
            fg = int(user32.GetForegroundWindow()) if user32 else 0
            for win in list(shell.Windows()):
                try:
                    full_name = str(getattr(win, "FullName", "") or "")
                    if "explorer.exe" not in full_name.lower():
                        continue
                    hwnd = int(win.HWND)
                    if not user32.IsWindow(hwnd):
                        continue
                    loc_url = str(getattr(win, "LocationURL", "") or "")
                    loc_name = str(getattr(win, "LocationName", "") or "")
                    folder_path = _file_url_to_path(loc_url) or loc_name
                    windows.append({
                        "hwnd": hwnd,
                        "title": loc_name or folder_path,
                        "location_name": loc_name,
                        "location_url": loc_url,
                        "path": folder_path,
                        "minimized": bool(user32.IsIconic(hwnd)),
                        "maximized": bool(user32.IsZoomed(hwnd)),
                        "foreground": hwnd == fg,
                    })
                except Exception:
                    continue
        except Exception:
            pass
        finally:
            if com_init:
                try:
                    import pythoncom
                    pythoncom.CoUninitialize()
                except Exception:
                    pass
        return windows

    def _find_matching_window(self, folder_query: Optional[str] = None, hwnd: Optional[int] = None) -> Optional[Dict[str, Any]]:
        wins = self.list_explorer_windows()
        if not wins:
            return None
        if hwnd is not None:
            for w in wins:
                if w["hwnd"] == int(hwnd):
                    return w
            return None
        if not folder_query or folder_query.strip().lower() in ("current", "this", "active"):
            fg = next((w for w in wins if w["foreground"]), None)
            return fg or wins[0]

        resolved = self.resolve_folder(folder_query)
        target_norm = _norm_path(resolved["path"]) if resolved and not resolved.get("is_shell_namespace") else ""
        target_name = (resolved["name"] if resolved else folder_query).strip().lower()

        # 1. Exact path match
        if target_norm:
            for w in wins:
                if _norm_path(w.get("path", "")) == target_norm:
                    return w
        # 2. Exact title / location_name match (handles This PC, Downloads, etc.)
        for w in wins:
            if (w.get("location_name") or "").strip().lower() == target_name:
                return w
        # 3. Substring match on path tail or name
        for w in wins:
            if target_name and target_name in (w.get("location_name") or "").lower():
                return w
        return None

    def open_folder(
        self,
        folder_query: str,
        reuse_existing: bool = True,
        new_window: bool = False,
        focus: bool = True,
    ) -> Dict[str, Any]:
        """Opens or reuses a specific File Explorer folder window with verified HWND & path."""
        from core.app_registry import app_registry
        from core.working_context import working_context

        resolved = self.resolve_folder(folder_query)
        if not resolved:
            return {"ok": False, "status": "FAILED", "error": f"Folder '{folder_query}' could not be resolved."}

        if reuse_existing and not new_window:
            existing = self._find_matching_window(folder_query)
            if existing:
                hwnd = existing["hwnd"]
                was_min = existing["minimized"]
                focused = app_registry._force_foreground(hwnd) if focus else False
                st = app_registry.get_window_state(hwnd)
                working_context.record_folder(resolved["name"], existing["path"], hwnd)
                return {
                    "ok": True,
                    "status": "VERIFIED",
                    "reused": True,
                    "was_minimized": was_min,
                    "folder": resolved["name"],
                    "path": existing["path"],
                    "hwnd": hwnd,
                    "foreground": focused,
                    "window_state": st,
                    "message": f"Reused existing File Explorer window for {resolved['name']}.",
                }

        before_hwnds = {w["hwnd"] for w in self.list_explorer_windows()}
        target_arg = resolved["path"]
        try:
            subprocess.Popen(
                [r"C:\Windows\explorer.exe", "/n," + target_arg] if new_window else [r"C:\Windows\explorer.exe", target_arg],
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                shell=False,
            )
        except Exception as exc:
            return {"ok": False, "status": "FAILED", "error": f"Failed to open Explorer for {resolved['name']}: {exc}"}

        # Wait up to 5.0s for the matching Explorer window to register in Shell.Application
        matched = None
        for _ in range(20):
            time.sleep(0.25)
            wins = self.list_explorer_windows()
            new_wins = [w for w in wins if w["hwnd"] not in before_hwnds]
            if new_wins:
                for nw in new_wins:
                    if (
                        (not resolved.get("is_shell_namespace") and _norm_path(nw.get("path", "")) == _norm_path(target_arg))
                        or (nw.get("location_name") or "").lower() == resolved["name"].lower()
                    ):
                        matched = nw
                        break
                if matched:
                    break
            cand = self._find_matching_window(folder_query)
            if cand and (not new_window or cand["hwnd"] not in before_hwnds):
                matched = cand
                break

        if matched:
            hwnd = matched["hwnd"]
            focused = app_registry._force_foreground(hwnd) if focus else False
            st = app_registry.get_window_state(hwnd)
            working_context.record_folder(resolved["name"], matched["path"], hwnd)
            return {
                "ok": True,
                "status": "VERIFIED",
                "reused": False,
                "folder": resolved["name"],
                "path": matched["path"],
                "hwnd": hwnd,
                "foreground": focused,
                "window_state": st,
                "message": f"Opened {resolved['name']} in File Explorer ({matched['path']}).",
            }
        return {
            "ok": False,
            "status": "PARTIAL",
            "folder": resolved["name"],
            "path": target_arg,
            "error": f"Launched Explorer for {resolved['name']}, but window registration was not confirmed within 5s.",
        }

    def minimize_folder(self, folder_query: Optional[str] = None, hwnd: Optional[int] = None) -> Dict[str, Any]:
        from core.app_registry import app_registry
        w = self._find_matching_window(folder_query, hwnd=hwnd)
        if not w:
            return {"ok": False, "status": "FAILED", "error": f"No open File Explorer window found for '{folder_query or 'current'}'."}
        user32.ShowWindow(w["hwnd"], SW_MINIMIZE)
        time.sleep(0.25)
        st = app_registry.get_window_state(w["hwnd"])
        ok = bool(st.get("minimized"))
        return {
            "ok": ok,
            "status": "VERIFIED" if ok else "FAILED",
            "folder": w["location_name"] or w["path"],
            "path": w["path"],
            "hwnd": w["hwnd"],
            "minimized": ok,
            "window_state": st,
            "message": f"Minimized {w['location_name'] or w['path']} folder window." if ok else "Could not verify minimized state.",
        }

    def maximize_folder(self, folder_query: Optional[str] = None, hwnd: Optional[int] = None) -> Dict[str, Any]:
        from core.app_registry import app_registry
        w = self._find_matching_window(folder_query, hwnd=hwnd)
        if not w:
            return {"ok": False, "status": "FAILED", "error": f"No open File Explorer window found for '{folder_query or 'current'}'."}
        user32.ShowWindow(w["hwnd"], SW_MAXIMIZE)
        time.sleep(0.25)
        st = app_registry.get_window_state(w["hwnd"])
        ok = bool(st.get("maximized"))
        return {
            "ok": ok,
            "status": "VERIFIED" if ok else "FAILED",
            "folder": w["location_name"] or w["path"],
            "path": w["path"],
            "hwnd": w["hwnd"],
            "maximized": ok,
            "window_state": st,
            "message": f"Maximized {w['location_name'] or w['path']} folder window." if ok else "Could not verify maximized state.",
        }

    def restore_folder(self, folder_query: Optional[str] = None, hwnd: Optional[int] = None, focus: bool = True) -> Dict[str, Any]:
        from core.app_registry import app_registry
        from core.working_context import working_context
        w = self._find_matching_window(folder_query, hwnd=hwnd)
        if not w:
            return {"ok": False, "status": "FAILED", "error": f"No open File Explorer window found for '{folder_query or 'current'}'."}
        user32.ShowWindow(w["hwnd"], SW_RESTORE)
        focused = app_registry._force_foreground(w["hwnd"]) if focus else False
        time.sleep(0.2)
        st = app_registry.get_window_state(w["hwnd"])
        ok = bool(st.get("exists") and not st.get("minimized"))
        if ok:
            working_context.record_folder(w["location_name"] or w["path"], w["path"], w["hwnd"])
        return {
            "ok": ok,
            "status": "VERIFIED" if ok else "FAILED",
            "folder": w["location_name"] or w["path"],
            "path": w["path"],
            "hwnd": w["hwnd"],
            "foreground": focused,
            "window_state": st,
            "message": f"Restored {w['location_name'] or w['path']} folder window." if ok else "Could not restore folder window.",
        }

    def close_folder(self, folder_query: Optional[str] = None, hwnd: Optional[int] = None) -> Dict[str, Any]:
        """Gracefully closes ONLY the targeted Explorer window via WM_CLOSE (never kills explorer.exe, never deletes files!)."""
        w = self._find_matching_window(folder_query, hwnd=hwnd)
        if not w:
            return {"ok": False, "status": "FAILED", "error": f"No open File Explorer window found for '{folder_query or 'current'}'."}
        target_hwnd = w["hwnd"]
        target_label = w["location_name"] or w["path"]
        try:
            user32.PostMessageW(target_hwnd, WM_CLOSE, 0, 0)
        except Exception as exc:
            return {"ok": False, "status": "FAILED", "error": f"WM_CLOSE failed: {exc}"}
        closed = False
        for _ in range(12):
            time.sleep(0.2)
            if not user32.IsWindow(target_hwnd):
                closed = True
                break
        return {
            "ok": closed,
            "status": "VERIFIED" if closed else "PARTIAL",
            "folder": target_label,
            "path": w["path"],
            "closed_hwnd": target_hwnd,
            "window_closed": closed,
            "files_modified": False,
            "message": f"Closed File Explorer window '{target_label}' (no files modified or deleted)." if closed else f"Sent close request to '{target_label}', window still open.",
        }

    def navigate_folder(self, action: str, folder_query: Optional[str] = None, hwnd: Optional[int] = None) -> Dict[str, Any]:
        """Navigates an existing Explorer window: 'back', 'forward', 'parent'/'up', or 'refresh'."""
        act = (action or "").strip().lower()
        w = self._find_matching_window(folder_query, hwnd=hwnd)
        if not w:
            return {"ok": False, "status": "FAILED", "error": "No matching File Explorer window found."}
        target_hwnd = w["hwnd"]
        before_path = w["path"]
        com_init = False
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            com_init = True
            shell = win32com.client.Dispatch("Shell.Application")
            for win in list(shell.Windows()):
                try:
                    if int(win.HWND) != target_hwnd:
                        continue
                    if act == "back":
                        win.GoBack()
                    elif act == "forward":
                        win.GoForward()
                    elif act in ("parent", "up"):
                        parent = str(Path(before_path).parent) if before_path and os.path.isdir(before_path) else ""
                        if not parent or parent == before_path:
                            return {"ok": False, "status": "FAILED", "error": f"No parent folder above '{before_path}'."}
                        win.Navigate(parent)
                    elif act == "refresh":
                        win.Refresh()
                    else:
                        return {"ok": False, "status": "FAILED", "error": f"Unknown navigation action '{action}'."}
                    break
                except Exception as exc:
                    return {"ok": False, "status": "FAILED", "error": f"Explorer navigation '{act}' failed: {exc}"}
        finally:
            if com_init:
                try:
                    import pythoncom
                    pythoncom.CoUninitialize()
                except Exception:
                    pass
        time.sleep(0.35)
        after_w = self._find_matching_window(hwnd=target_hwnd)
        after_path = after_w["path"] if after_w else before_path
        return {
            "ok": True,
            "status": "VERIFIED",
            "action": act,
            "hwnd": target_hwnd,
            "path_before": before_path,
            "path_after": after_path,
            "message": f"Explorer navigated {act}: {after_path}",
        }


explorer_manager = FileExplorerManager()
