# Integration Guide: Generic Agent Runtimes (Python / Node)

This guide provides drop-in reference implementations for custom Python or Node.js agent runtimes (such as LangChain, LlamaIndex, AutoGen, CrewAI, or standalone scripts).

---

## 1. Minimal Python Reference Implementation

A complete, self-contained Python adapter requiring only standard library `sqlite3` and `json`:

```python
import sqlite3
import json
import uuid
import re
from typing import List, Dict, Any, Optional

class AgentMemoryEngine:
    def __init__(self, db_path: str = "./agent_memory.db"):
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self):
        with self.conn:
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    uuid TEXT UNIQUE NOT NULL,
                    category TEXT NOT NULL,
                    project TEXT NOT NULL DEFAULT 'global',
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    status TEXT DEFAULT 'active',
                    superseded_by TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            self.conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                    title, content, category UNINDEXED,
                    content='memories', content_rowid='id'
                );
            """)

    def store_memory(self, title: str, content: str, category: str, project: str = "global") -> str:
        # Check duplicate/contradiction
        existing = self.search(query=title, category=category, limit=3)
        superseded_id = None
        for item in existing:
            if item["title"].strip().lower() == title.strip().lower():
                superseded_id = item["uuid"]
                with self.conn:
                    self.conn.execute("UPDATE memories SET status='superseded' WHERE uuid=?", (superseded_id,))
                break

        mem_uuid = str(uuid.uuid4())
        with self.conn:
            cursor = self.conn.execute(
                "INSERT INTO memories (uuid, category, project, title, content, status, superseded_by) VALUES (?, ?, ?, ?, ?, 'active', ?)",
                (mem_uuid, category, project, title, content, superseded_id)
            )
            rowid = cursor.lastrowid
            self.conn.execute(
                "INSERT INTO memories_fts (rowid, title, content, category) VALUES (?, ?, ?, ?)",
                (rowid, title, content, category)
            )
        return mem_uuid

    def search(self, query: str, category: Optional[str] = None, limit: int = 5) -> List[Dict[str, Any]]:
        clean_terms = [re.sub(r'[^a-zA-Z0-9_-]', '', w) for w in query.split() if len(w) > 1]
        if not clean_terms:
            return []
        match_expr = " OR ".join([f'"{t}"*' for t in clean_terms[:6]])
        sql = """
            SELECT m.uuid, m.category, m.title, m.content, bm25(memories_fts) as score
            FROM memories_fts fts
            JOIN memories m ON m.id = fts.rowid
            WHERE memories_fts MATCH ? AND m.status = 'active'
        """
        params = [match_expr]
        if category:
            sql += " AND m.category = ?"
            params.append(category)
        sql += " ORDER BY score ASC LIMIT ?"
        params.append(limit)

        cursor = self.conn.execute(sql, params)
        return [dict(row) for row in cursor.fetchall()]

    def assemble_context_block(self, query: str, token_budget: int = 1500) -> str:
        hits = self.search(query=query, limit=8)
        if not hits:
            return ""
        
        lines = ["<!-- BEGIN PERSISTENT_MEMORY_INJECTION -->", "## Relevant Agent Memories:"]
        used_chars = 0
        max_chars = token_budget * 4  # ~4 chars per token
        
        for h in hits:
            entry = f"- **[{h['category'].upper()}] {h['title']}**: {h['content']}\n"
            if used_chars + len(entry) > max_chars:
                break
            lines.append(entry)
            used_chars += len(entry)
            
        lines.append("<!-- END PERSISTENT_MEMORY_INJECTION -->")
        return "\n".join(lines)
```

---

## 2. LangChain Integration Example

In a LangChain callback or custom retriever:

```python
from langchain.schema import BaseRetriever, Document

class SQLiteFTS5MemoryRetriever(BaseRetriever):
    memory_engine: AgentMemoryEngine

    def _get_relevant_documents(self, query: str) -> List[Document]:
        results = self.memory_engine.search(query=query, limit=5)
        return [
            Document(page_content=r["content"], metadata={"title": r["title"], "category": r["category"]})
            for r in results
        ]
```
