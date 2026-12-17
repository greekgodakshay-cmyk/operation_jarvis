"""
Standalone Quickstart: Autonomous Agent with Categorized SQLite FTS5 Memory.
Zero external cloud dependencies. Uses standard Python 3.9+ sqlite3.
"""
import sqlite3
import uuid
import re
from typing import List, Dict, Any, Optional

class QuickstartMemoryAgent:
    def __init__(self, db_path: str = ":memory:"):
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self._init_database()

    def _init_database(self):
        with self.conn:
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    uuid TEXT UNIQUE NOT NULL,
                    category TEXT NOT NULL,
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

    def record_decision(self, title: str, content: str, category: str = "architecture_decisions") -> str:
        # Check for supersession
        existing = self.query(title, category=category, limit=1)
        superseded_id = None
        if existing and existing[0]["title"].lower().strip() == title.lower().strip():
            superseded_id = existing[0]["uuid"]
            with self.conn:
                self.conn.execute("UPDATE memories SET status='superseded' WHERE uuid=?", (superseded_id,))
            print(f"[MEMORY] Superseded older rule: '{existing[0]['title']}' (UUID: {superseded_id})")

        mem_uuid = str(uuid.uuid4())
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO memories (uuid, category, title, content, status, superseded_by) VALUES (?, ?, ?, ?, 'active', ?)",
                (mem_uuid, category, title, content, superseded_id)
            )
            rowid = cur.lastrowid
            self.conn.execute(
                "INSERT INTO memories_fts (rowid, title, content, category) VALUES (?, ?, ?, ?)",
                (rowid, title, content, category)
            )
        print(f"[MEMORY] Stored active memory: '{title}' in [{category}]")
        return mem_uuid

    def query(self, search_text: str, category: Optional[str] = None, limit: int = 5) -> List[Dict[str, Any]]:
        tokens = [re.sub(r'[^a-zA-Z0-9_-]', '', w) for w in search_text.split() if len(w) > 1]
        if not tokens:
            return []
        match_query = " OR ".join([f'"{t}"*' for t in tokens[:6]])
        sql = """
            SELECT m.uuid, m.category, m.title, m.content, bm25(memories_fts) as rank
            FROM memories_fts fts
            JOIN memories m ON m.id = fts.rowid
            WHERE memories_fts MATCH ? AND m.status = 'active'
        """
        params = [match_query]
        if category:
            sql += " AND m.category = ?"
            params.append(category)
        sql += " ORDER BY rank ASC LIMIT ?"
        params.append(limit)

        cur = self.conn.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def assemble_prompt_context(self, user_prompt: str, token_budget: int = 1000) -> str:
        hits = self.query(user_prompt, limit=5)
        if not hits:
            return ""
        lines = [
            "<!-- PERSISTENT_MEMORY_INJECTION -->",
            "### Relevant Project Knowledge:"
        ]
        used_tokens = 0
        for h in hits:
            entry = f"- **[{h['category']}] {h['title']}**: {h['content']}"
            cost = int(len(entry) / 4) + 1
            if used_tokens + cost <= token_budget:
                lines.append(entry)
                used_tokens += cost
            else:
                break
        lines.append("<!-- END_PERSISTENT_MEMORY_INJECTION -->")
        return "\n".join(lines)


if __name__ == "__main__":
    print("=== Operation JARVIS: Memory Engine Quickstart ===")
    agent = QuickstartMemoryAgent()

    # 1. Ingest an architectural decision
    agent.record_decision(
        title="Database Engine",
        content="Use SQLite with FTS5 for all embedded search. Prohibit external database server daemons.",
        category="architecture_decisions"
    )

    # 2. Ingest a project convention
    agent.record_decision(
        title="Commit Message Format",
        content="Follow Conventional Commits (feat, fix, docs, refactor). No co-author signatures.",
        category="project_conventions"
    )

    # 3. Simulate an evolving rule (supersession)
    agent.record_decision(
        title="Database Engine",
        content="Use SQLite with FTS5 enabled and WAL journal mode for concurrent read access.",
        category="architecture_decisions"
    )

    # 4. Assemble dynamic context for an incoming prompt
    prompt = "Configure SQLite database connection for our new test suite"
    context = agent.assemble_prompt_context(prompt)
    print("\n--- INJECTED CONTEXT ---")
    print(context)
