"""
Adapter for Persistent Local AI Memory Ecosystem (LOCAL_AI_MEMORY).
Integrates seamlessly with existing SQLite FTS5 database, category budgets, and writer logic.
"""
import os
import sqlite3
import sys
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from config.settings import settings
from security.injection_guard import injection_guard
from security.secret_redactor import redact_text

# Ensure engine package is importable
memory_root_str = str(settings.memory_root)
if memory_root_str not in sys.path:
    sys.path.insert(0, memory_root_str)

from engine.db import MemoryDB
from engine.indexer import MemoryIndexer
from engine.retriever import MemoryRetriever
from engine.writer import MemoryWriter
from engine.monitor import StorageMonitor

MEMORY_ACCESS_MATRIX: Dict[str, Dict[str, Any]] = {
    "operation_jarvis": {
        "read": True,
        "write": True,
        "denied_categories": frozenset(),
    },
    "qwen_local": {
        "read": True,
        "write": True,
        "denied_categories": frozenset(),
    },
    "bonsai_local": {
        "read": True,
        "write": True,
        "denied_categories": frozenset(),
    },
    "codex": {
        "read": True,
        "write": True,
        "denied_categories": frozenset({"01_PERSONAL_PREFERENCES"}),
    },
    "antigravity": {
        "read": True,
        "write": False,
        "denied_categories": frozenset({"01_PERSONAL_PREFERENCES"}),
    },
    "opensky": {
        "read": True,
        "write": False,
        "denied_categories": frozenset({"01_PERSONAL_PREFERENCES"}),
    },
}


def authorize_memory_client(
    client_id: str,
    action: str,
    category: Optional[str] = None,
) -> Tuple[bool, str]:
    """Enforce per-client identity, read/write separation, and category namespace access."""
    policy = MEMORY_ACCESS_MATRIX.get(client_id)
    if not policy:
        return False, f"Unknown memory client identity: {client_id}"
    if action == "write" and not policy.get("write", False):
        return False, f"Client '{client_id}' is read-only and cannot write memory."
    if action == "read" and not policy.get("read", False):
        return False, f"Client '{client_id}' lacks read permission."
    if category and category in policy.get("denied_categories", frozenset()):
        return False, f"Client '{client_id}' is denied access to namespace '{category}'."
    return True, "ok"


class LocalMemoryAdapter:
    def __init__(self, memory_root: Optional[Path] = None):
        self.root = memory_root or settings.memory_root
        self.db_path = settings.memory_db_path
        self.config_path = settings.memory_config_path

        self.db = MemoryDB(str(self.db_path))
        self.indexer = MemoryIndexer(str(self.root), self.db)
        self.retriever = MemoryRetriever(self.db, str(self.root))
        self.writer = MemoryWriter(str(self.root), self.db, self.indexer, self.retriever)
        self.monitor = StorageMonitor(str(self.root), str(self.config_path), self.db)

        # Multi-tier memory stores
        self._working_memory: Dict[str, Dict[str, Any]] = {}
        self._session_memory: List[Dict[str, str]] = []

    def get_working_memory(self, task_id: str) -> Dict[str, Any]:
        """Returns temporary working scratchpad for an active task."""
        return self._working_memory.get(task_id, {})

    def set_working_memory(self, task_id: str, key: str, value: Any):
        """Sets a key in active task working scratchpad."""
        if task_id not in self._working_memory:
            self._working_memory[task_id] = {}
        self._working_memory[task_id][key] = value

    def clear_working_memory(self, task_id: str):
        """Cleans up task working memory upon task completion."""
        self._working_memory.pop(task_id, None)

    def append_session_message(self, role: str, content: str):
        """Appends to short-term session conversation buffer."""
        self._session_memory.append({"role": role, "content": content})
        if len(self._session_memory) > 30:
            # Keep recent 25 messages, compress older
            self._session_memory = self._session_memory[-25:]

    def get_compressed_session_context(self, max_tokens: int = 1500) -> str:
        """Compresses session memory into compact markdown bullets."""
        if not self._session_memory:
            return ""
        lines = []
        for msg in self._session_memory[-10:]:
            lines.append(f"- **{msg['role'].capitalize()}**: {msg['content'][:180]}")
        return "\n".join(lines)

    def detect_duplicate_or_contradiction(self, title: str, content: str, project: Optional[str] = None) -> Dict[str, Any]:
        """
        Inspects existing records to identify duplicates or contradictions/supersessions
        before storing new memories.
        """
        existing = self.search(query=title, project=project, limit=5)
        title_lower = title.strip().lower()
        title_words = set(re.findall(r"\w+", title_lower)) - {"a", "an", "the", "in", "on", "for", "of", "and", "or", "is", "sacrificial"}

        for item in existing:
            item_title = item.get("title", "").lower()
            if title_lower == item_title:
                return {
                    "has_conflict": True,
                    "conflict_type": "exact_duplicate_title",
                    "matched_id": item.get("id"),
                    "matched_title": item.get("title"),
                    "recommendation": "Use memory_update with revision changelog instead of duplicate store."
                }
            
            # Check for semantic contradiction / supersession
            item_words = set(re.findall(r"\w+", item_title)) - {"a", "an", "the", "in", "on", "for", "of", "and", "or", "is", "sacrificial"}
            overlap = title_words.intersection(item_words)
            
            supersession_terms = {"migrate", "migrated", "migration", "deprecate", "deprecated", "deprecation", 
                                  "replace", "replaced", "moved", "changed", "superseded", "collision", "upgrade"}
            content_lower = content.lower()
            has_supersession_intent = any(term in content_lower or term in title_lower for term in supersession_terms)

            if len(overlap) >= 2 and has_supersession_intent:
                return {
                    "has_conflict": True,
                    "conflict_type": "entity_attribute_supersession",
                    "matched_id": item.get("id"),
                    "matched_title": item.get("title"),
                    "overlapping_terms": list(overlap),
                    "recommendation": f"New memory supersedes or contradicts '{item.get('title')}'. Archive or update older record."
                }

        return {"has_conflict": False, "conflict_type": None}

    def search(
        self,
        query: str,
        category: Optional[str] = None,
        project: Optional[str] = None,
        limit: int = 5
    ) -> List[Dict[str, Any]]:
        """
        Searches BM25 SQLite FTS5 memory index with timestamp supersession awareness
        and recency tie-breaking.
        """
        raw_results = self.retriever.search(
            query=query,
            category=category,
            project=project,
            limit=limit * 2
        )
        if not raw_results:
            return []

        # Analyze supersession relationships by entity and timestamps
        annotated: List[Dict[str, Any]] = []
        seen_topics: Dict[str, str] = {} # topic_key -> latest_id

        # First pass: sort chronologically to identify supersession
        # Sort by updated_at descending
        sorted_by_date = sorted(raw_results, key=lambda x: x.get("updated_at") or "", reverse=True)
        
        superseded_ids = set()
        for i, item in enumerate(sorted_by_date):
            words = set(re.findall(r"\w+", item.get("title", "").lower())) - {"a", "an", "the", "for", "in", "on", "of", "sacrificial"}
            snippet_words = set(re.findall(r"\w+", item.get("snippet", "").lower()))
            combined_terms = words.union(snippet_words)
            
            # Check if this older item was superseded by an earlier (newer) item
            for newer_item in sorted_by_date[:i]:
                newer_words = set(re.findall(r"\w+", newer_item.get("title", "").lower())) - {"a", "an", "the", "for", "in", "on", "of", "sacrificial"}
                shared = words.intersection(newer_words)
                newer_snippet = newer_item.get("snippet", "").lower()
                if len(shared) >= 2 and any(t in newer_snippet for t in ["migrated", "deprecated", "moved", "superseded", "changed"]):
                    superseded_ids.add(item.get("id"))
                    item["is_superseded"] = True
                    item["superseded_by"] = newer_item.get("id")
                    item["snippet"] = f"[SUPERSEDED by {newer_item.get('id')}]: {item.get('snippet')}"
                    break

        # Re-sort giving preference to non-superseded recent records while respecting BM25
        # Penalize superseded records in rank
        for item in raw_results:
            if item.get("id") in superseded_ids:
                item["is_superseded"] = True
                # Increase BM25 rank value (in SQLite BM25, lower/more negative is better)
                item["rank"] = item.get("rank", 0.0) + 10.0
            else:
                item["is_superseded"] = False

        raw_results.sort(key=lambda x: (x.get("is_superseded", False), x.get("rank", 0.0)))
        return raw_results[:limit]

    def store(
        self,
        title: str,
        content: str,
        category: Optional[str] = None,
        project: str = "global",
        importance: str = "normal",
        tags: Optional[List[str]] = None,
        source: str = "operation_jarvis",
        confidence: float = 1.0,
        task_id: Optional[str] = None,
        client_id: str = "operation_jarvis",
    ) -> Dict[str, Any]:
        """Stores a new verified memory record with provenance, secret filtering, and poisoning defense."""
        allowed, reason = authorize_memory_client(client_id, "write", category=category)
        if not allowed:
            return {"success": False, "ok": False, "error": reason}

        if injection_guard.scan_for_injection(title) or injection_guard.scan_for_injection(content):
            return {
                "success": False,
                "ok": False,
                "error": "Memory write rejected: potential prompt-injection directive detected.",
            }

        safe_content = redact_text(content)
        conflict = self.detect_duplicate_or_contradiction(title, safe_content, project=project)
        if conflict["has_conflict"] and conflict["conflict_type"] == "exact_duplicate_title":
            matched_id = conflict["matched_id"]
            return self.update(
                target_id_or_title=matched_id or title,
                content=safe_content,
                changelog=f"Automatic non-destructive update from task {task_id or source}",
                category=category,
                importance=importance
            )

        provenance_tag = f"provenance:task={task_id or 'direct'}|conf={confidence}"
        merged_tags = list(tags or [])
        if provenance_tag not in merged_tags:
            merged_tags.append(provenance_tag)

        return self.writer.store(
            title=title,
            content=safe_content,
            category=category,
            project=project,
            importance=importance,
            tags=merged_tags,
            source=source
        )

    def retrieve_within_budget(
        self,
        query: str,
        max_tokens: int = 450,
        category: Optional[str] = None,
        project: Optional[str] = None,
        limit: int = 5,
        client_id: str = "operation_jarvis",
    ) -> Dict[str, Any]:
        """Context-budget-aware, injection-sanitized, namespace-filtered memory retrieval."""
        allowed, reason = authorize_memory_client(client_id, "read", category=category)
        if not allowed:
            return {"ok": False, "error": reason, "hits": [], "context_text": ""}

        policy = MEMORY_ACCESS_MATRIX.get(client_id, {})
        denied_cats = policy.get("denied_categories", frozenset())
        raw_hits = self.search(query=query, category=category, project=project, limit=limit * 2)

        char_budget = max(200, int(max_tokens) * 4)
        used_chars = 0
        seen_ids = set()
        safe_hits: List[Dict[str, Any]] = []
        lines: List[str] = []

        for item in raw_hits:
            if len(safe_hits) >= limit:
                break
            mid = item.get("id")
            if mid in seen_ids:
                continue
            if item.get("category") in denied_cats:
                continue
            seen_ids.add(mid)
            snippet = redact_text(str(item.get("snippet") or ""))
            if injection_guard.scan_for_injection(snippet):
                snippet = injection_guard.wrap_untrusted_content(snippet, source_identifier="memory_record")
            snippet = snippet[:360]
            line = f"- [{mid}] ({item.get('project')}/{item.get('category')}): {snippet}"
            if used_chars + len(line) > char_budget and safe_hits:
                break
            used_chars += len(line) + 1
            safe_item = dict(item)
            safe_item["snippet"] = snippet
            safe_hits.append(safe_item)
            lines.append(line)

        return {
            "ok": True,
            "hits": safe_hits,
            "context_text": "\n".join(lines),
            "approx_tokens": max(0, used_chars // 4),
        }

    def safe_backup(self, dest_path: Path) -> Dict[str, Any]:
        """Creates a consistent WAL-safe SQLite backup using sqlite3.Connection.backup()."""
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.db.get_connection() as src_conn:
            dst_conn = sqlite3.connect(str(dest))
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
        return {"ok": True, "backup_path": str(dest), "size_bytes": dest.stat().st_size}

    def update(
        self,
        target_id_or_title: str,
        content: str,
        changelog: str,
        category: Optional[str] = None,
        importance: Optional[str] = None
    ) -> Dict[str, Any]:
        """Updates an existing memory record with version tracking."""
        return self.writer.update(
            memory_id_or_path=target_id_or_title,
            content=content,
            changelog=changelog,
            importance=importance
        )

    def get(self, memory_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves a single memory record by its ID, returning metadata and content."""
        row = self.db.find_by_id(memory_id)
        if not row:
            return None
        rec = dict(row)
        content = ""
        try:
            with self.db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute("SELECT content FROM memories_fts WHERE id = ?", (memory_id,))
                c_row = cur.fetchone()
                if c_row and c_row[0]:
                    content = c_row[0]
        except Exception:
            pass

        if not content and rec.get("file_path") and os.path.exists(rec["file_path"]):
            try:
                with open(rec["file_path"], "r", encoding="utf-8", errors="replace") as f:
                    content = f.read()
            except Exception:
                pass

        rec["content"] = content
        return rec

    def get_status(self) -> Dict[str, Any]:
        """Returns storage utilization across categories."""
        try:
            data = self.monitor.check_storage()
            data["healthy"] = len(data.get("alerts", [])) == 0
            return data
        except Exception as e:
            return {"healthy": False, "error": str(e), "total_used_mb": 0}

    def get_project_overview(self, project: str = "global") -> Dict[str, Any]:
        """Provides an aggregated overview of memory records by project."""
        try:
            with self.db.get_connection() as conn:
                cur = conn.cursor()
                cur.execute("SELECT count(*) FROM memories")
                total = cur.fetchone()[0]
                cur.execute("SELECT category, count(*) FROM memories GROUP BY category")
                cats = {r[0]: r[1] for r in cur.fetchall()}
                return {
                    "ok": True,
                    "project": project,
                    "total_memories": total,
                    "categories": cats
                }
        except Exception as e:
            return {"ok": False, "error": str(e), "total_memories": 0}

class LazyMemoryAdapter:
    """Defer private-memory access until a memory capability is actually used.

    The security-demo gateway and its audit dashboard do not require the separate
    ``LOCAL_AI_MEMORY`` store.  Eagerly opening that store at application import
    made the whole local gateway unavailable when the optional store was offline
    or intentionally inaccessible.  This proxy preserves existing callers while
    failing closed for memory mutations and without probing the private store.
    """

    def __init__(self) -> None:
        self._delegate: Optional[LocalMemoryAdapter] = None
        self._retry_at = 0.0
        self._init_lock = threading.Lock()
        self._working_memory: Dict[str, Dict[str, Any]] = {}
        self._session_memory: List[Dict[str, str]] = []

    def _get_delegate(self) -> Optional[LocalMemoryAdapter]:
        if self._delegate is not None:
            return self._delegate
        with self._init_lock:
            if self._delegate is None and time.monotonic() >= self._retry_at:
                try:
                    self._delegate = LocalMemoryAdapter()
                except Exception:
                    self._retry_at = time.monotonic() + 30
            return self._delegate

    def is_available(self) -> bool:
        return self._get_delegate() is not None

    def search(self, *args: Any, **kwargs: Any) -> List[Dict[str, Any]]:
        delegate = self._get_delegate()
        return delegate.search(*args, **kwargs) if delegate else []

    def retrieve_within_budget(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        delegate = self._get_delegate()
        return delegate.retrieve_within_budget(*args, **kwargs) if delegate else {
            "ok": False, "error": "private_memory_unavailable", "hits": [], "context_text": ""
        }

    def safe_backup(self, dest_path: Path) -> Dict[str, Any]:
        delegate = self._get_delegate()
        return delegate.safe_backup(dest_path) if delegate else {
            "ok": False, "error": "private_memory_unavailable"
        }

    def get(self, *args: Any, **kwargs: Any) -> Optional[Dict[str, Any]]:
        delegate = self._get_delegate()
        return delegate.get(*args, **kwargs) if delegate else None

    def store(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        delegate = self._get_delegate()
        return delegate.store(*args, **kwargs) if delegate else {
            "ok": False, "error": "private_memory_unavailable"
        }

    def update(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        delegate = self._get_delegate()
        return delegate.update(*args, **kwargs) if delegate else {
            "ok": False, "error": "private_memory_unavailable"
        }

    def get_status(self) -> Dict[str, Any]:
        delegate = self._get_delegate()
        return delegate.get_status() if delegate else {
            "healthy": False, "available": False,
            "error": "private_memory_unavailable",
        }

    def get_project_overview(self, project: str = "global") -> Dict[str, Any]:
        delegate = self._get_delegate()
        return delegate.get_project_overview(project) if delegate else {
            "ok": False, "project": project, "total_memories": 0,
            "error": "private_memory_unavailable",
        }

    def get_working_memory(self, task_id: str) -> Dict[str, Any]:
        return self._working_memory.get(task_id, {})

    def set_working_memory(self, task_id: str, key: str, value: Any) -> None:
        self._working_memory.setdefault(task_id, {})[key] = value

    def clear_working_memory(self, task_id: str) -> None:
        self._working_memory.pop(task_id, None)

    def append_session_message(self, role: str, content: str) -> None:
        self._session_memory.append({"role": role, "content": content})
        self._session_memory = self._session_memory[-25:]

    def get_compressed_session_context(self, max_tokens: int = 1500) -> str:
        return "\n".join(
            f"- **{item['role'].capitalize()}**: {item['content'][:180]}"
            for item in self._session_memory[-10:]
        )


memory_adapter = LazyMemoryAdapter()
