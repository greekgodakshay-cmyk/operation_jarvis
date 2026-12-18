"""
Typed Ephemeral Contextual Working Memory for Operation JARVIS (Omega Sovereign v7.0).

Stores session-scoped references ("close it", "minimize that folder", "bring it back",
"search the same thing in Brave", "open the second email", "summarize that reply",
"write it in Notepad") WITHOUT polluting persistent SQLite personal memory or storing
raw sensitive email bodies / credentials.
"""
import ctypes
import sys
import time
from typing import Any, Dict, List, Optional

user32 = ctypes.windll.user32 if sys.platform == "win32" else None


def _hwnd_alive(hwnd: Optional[int]) -> bool:
    if not hwnd or not user32:
        return False
    try:
        return bool(user32.IsWindow(int(hwnd)))
    except Exception:
        return False


class WorkingContext:
    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.last_app: Optional[Dict[str, Any]] = None
        self.last_folder: Optional[Dict[str, Any]] = None
        self.previous_folder: Optional[Dict[str, Any]] = None
        self.last_browser: Optional[Dict[str, Any]] = None
        self.last_search_query: Optional[str] = None
        self.last_email_list: List[Dict[str, Any]] = []
        self.last_email_ref: Optional[Dict[str, Any]] = None
        self.last_thread_id: Optional[str] = None
        self.last_reply_check: Optional[Dict[str, Any]] = None
        self.last_result_text: Optional[str] = None
        self.last_task_id: Optional[str] = None
        self.active_target_type: Optional[str] = None  # "app" | "folder" | "browser" | "email"
        self.updated_at: float = time.time()

    def record_app(self, app_id: str, name: str, hwnd: Optional[int] = None) -> None:
        self.last_app = {"app_id": app_id, "name": name, "hwnd": hwnd, "ts": time.time()}
        self.active_target_type = "app"
        self.updated_at = time.time()

    def record_folder(self, name: str, path: str, hwnd: Optional[int] = None) -> None:
        if self.last_folder and self.last_folder.get("hwnd") != hwnd:
            self.previous_folder = dict(self.last_folder)
        self.last_folder = {"name": name, "path": path, "hwnd": hwnd, "ts": time.time()}
        self.active_target_type = "folder"
        self.updated_at = time.time()

    def record_browser(self, browser_id: str, name: str, hwnd: Optional[int] = None, query: Optional[str] = None, url: Optional[str] = None) -> None:
        self.last_browser = {"browser_id": browser_id, "name": name, "hwnd": hwnd, "url": url, "ts": time.time()}
        if query:
            self.last_search_query = query
        self.active_target_type = "browser"
        self.updated_at = time.time()

    def record_emails(self, messages: List[Dict[str, Any]], query: str = "") -> None:
        # Store compact references only (never persist raw email bodies to SQLite memory)
        refs = []
        for m in messages[:25]:
            refs.append({
                "id": m.get("id") or m.get("message_id"),
                "thread_id": m.get("thread_id"),
                "sender": m.get("sender") or m.get("from"),
                "sender_email": m.get("sender_email"),
                "subject": m.get("subject"),
                "date": m.get("date") or m.get("received_at"),
                "url": m.get("url") or m.get("link"),
                "snippet": str(m.get("snippet") or "")[:240],
                "query": query,
            })
        self.last_email_list = refs
        if refs:
            self.last_email_ref = refs[0]
            self.last_thread_id = refs[0].get("thread_id")
        self.active_target_type = "email"
        self.updated_at = time.time()

    def record_reply_check(self, sender_query: str, reply_status: Dict[str, Any]) -> None:
        self.last_reply_check = {
            "sender_query": sender_query,
            "has_reply": reply_status.get("has_reply"),
            "classification": reply_status.get("classification"),
            "latest_message": reply_status.get("latest_message"),
            "summary": reply_status.get("summary"),
            "ts": time.time(),
        }
        if reply_status.get("latest_message"):
            msg = reply_status["latest_message"]
            self.last_email_ref = {
                "id": msg.get("id") or msg.get("message_id"),
                "thread_id": msg.get("thread_id"),
                "sender": msg.get("sender"),
                "sender_email": msg.get("sender_email"),
                "subject": msg.get("subject"),
                "date": msg.get("date"),
                "url": msg.get("url"),
                "snippet": str(msg.get("snippet") or msg.get("body") or "")[:400],
            }
            self.last_thread_id = msg.get("thread_id")
        self.last_result_text = reply_status.get("summary") or self.last_result_text
        self.active_target_type = "email"
        self.updated_at = time.time()

    def record_result_text(self, text: str, task_id: Optional[str] = None) -> None:
        self.last_result_text = (text or "")[:8000]
        if task_id:
            self.last_task_id = task_id
        self.updated_at = time.time()

    def get_email_by_ordinal(self, index_1based: int) -> Optional[Dict[str, Any]]:
        if 1 <= index_1based <= len(self.last_email_list):
            return self.last_email_list[index_1based - 1]
        return None

    def get_validated_target(self) -> Optional[Dict[str, Any]]:
        """Returns the most recent active target validated against live Win32 HWND state."""
        t = self.active_target_type
        if t == "folder" and self.last_folder:
            return {"type": "folder", **self.last_folder, "hwnd_alive": _hwnd_alive(self.last_folder.get("hwnd"))}
        if t == "browser" and self.last_browser:
            return {"type": "browser", **self.last_browser, "hwnd_alive": _hwnd_alive(self.last_browser.get("hwnd"))}
        if t == "app" and self.last_app:
            return {"type": "app", **self.last_app, "hwnd_alive": _hwnd_alive(self.last_app.get("hwnd"))}
        if t == "email" and self.last_email_ref:
            return {"type": "email", **self.last_email_ref}
        return None

    def snapshot(self) -> Dict[str, Any]:
        return {
            "active_target_type": self.active_target_type,
            "last_app": self.last_app,
            "last_folder": self.last_folder,
            "previous_folder": self.previous_folder,
            "last_browser": self.last_browser,
            "last_search_query": self.last_search_query,
            "email_count": len(self.last_email_list),
            "last_email_subject": self.last_email_ref.get("subject") if self.last_email_ref else None,
            "last_thread_id": self.last_thread_id,
            "last_task_id": self.last_task_id,
        }


working_context = WorkingContext()
