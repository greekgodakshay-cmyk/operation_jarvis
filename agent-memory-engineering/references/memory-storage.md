# Memory Storage Engine & Schema Design

## 1. Storage Rationale: SQLite FTS5

While vector embeddings (Dense Retrieval) excel at finding vaguely phrased concepts, they frequently fail in software engineering on:
- Exact symbol names (e.g. `UserAuthenticationError` vs `UserAuthError`).
- CLI flags, config keys, and environment variables (e.g. `--strict-null-checks`).
- Numerical version numbers and file paths.

**SQLite with the FTS5 (Full-Text Search 5) extension** provides:
- Embedded execution: zero daemon processes, zero network latency, zero port conflicts.
- Native BM25 relevance ranking algorithm.
- Prefix searching (`prefix*`), boolean operators (`AND`, `OR`, `NOT`), and phrase queries (`"exact match"`).
- ACID transaction guarantees ensuring memory integrity during unexpected process termination.

---

## 2. Relational Database Schema

The reference storage engine utilizes a dual-table structure: a relational master table storing full metadata and history, and an FTS5 virtual table indexing searchable text.

```sql
-- 1. Master Memory Table
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uuid TEXT UNIQUE NOT NULL,
    category TEXT NOT NULL,              -- e.g., 'architecture', 'user_preference', 'convention', 'bugfix'
    project TEXT NOT NULL DEFAULT 'global',
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    tags TEXT,                           -- Comma-separated or JSON array of tags
    importance INTEGER DEFAULT 3,        -- Scale 1 (low) to 5 (critical)
    status TEXT DEFAULT 'active',        -- 'active', 'superseded', 'archived'
    superseded_by INTEGER REFERENCES memories(id),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Indexing for category and status filtering
CREATE INDEX IF NOT EXISTS idx_memories_category_status ON memories(category, status);
CREATE INDEX IF NOT EXISTS idx_memories_project ON memories(project);

-- 2. FTS5 Virtual Table for BM25 Search
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    title,
    content,
    tags,
    category UNINDEXED,
    content='memories',
    content_rowid='id',
    tokenize='porter unicode61'
);

-- 3. Automatic Synchronization Triggers
CREATE TRIGGER IF NOT EXISTS trg_memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, title, content, tags, category)
    VALUES (new.id, new.title, new.content, new.tags, new.category);
END;

CREATE TRIGGER IF NOT EXISTS trg_memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, title, content, tags, category)
    VALUES ('delete', old.id, old.title, old.content, old.tags, old.category);
END;

CREATE TRIGGER IF NOT EXISTS trg_memories_au AFTER UPDATE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, title, content, tags, category)
    VALUES ('delete', old.id, old.title, old.content, old.tags, old.category);
    INSERT INTO memories_fts(rowid, title, content, tags, category)
    VALUES (new.id, new.title, new.content, new.tags, new.category);
END;
```

---

## 3. Supported Categories and Taxonomy

To ensure balanced context injection, memories must be tagged with an explicit category:

| Category | Typical Contents | Default Token Quota | Retention Priority |
| :--- | :--- | :--- | :--- |
| `architecture_decisions` | System boundaries, technology choices, invariants | 600 tokens | Highest (Permanent) |
| `user_preferences` | Formatting style, naming quirks, operator persona | 300 tokens | High |
| `project_conventions` | Git commit patterns, testing commands, directory rules | 400 tokens | High |
| `error_resolutions` | Past bug fixes, root causes, tricky corner cases | 400 tokens | Medium |
| `active_context` | Project milestones, ongoing sprint goals | 300 tokens | Medium (Dynamic) |

---

## 4. Database Maintenance & Pruning

Over long agent lifecycles, memory databases can accumulate superseded records. Implement these maintenance routines:

1. **FTS5 Optimization**:
   ```sql
   INSERT INTO memories_fts(memories_fts) VALUES('optimize');
   ```
2. **Archival Routine**:
   Move memories with `status = 'superseded'` that have not been accessed in > 60 days into an archival table or clean export to keep search queries ultra-fast (<2ms).
3. **VACUUM**:
   Run `VACUUM;` periodically (or upon agent shutdown) to reclaim unused disk pages.
