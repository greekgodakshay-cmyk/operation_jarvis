# Architecture Deep Dive: Multi-Tier Agent Memory

## 1. Executive Summary

Standard language models are stateless by design. When deployed inside autonomous developer agents (e.g. Claude Code, Cursor, Copilot Workspace, custom orchestrators), developers frequently encounter a difficult trade-off:
- Either re-send raw chat history (causing context bloat, slow time-to-first-token, high costs, and eventual token exhaustion),
- Or depend on opaque cloud vector stores (which introduce latency, external security attack surfaces, subscription bills, and high false-positive retrieval rates on short keywords).

**Agent Memory Engineering** solves this with a structured **Three-Tier Architecture** that enforces clear operational boundaries between short-term working state, conversation history, and long-term authoritative knowledge.

---

## 2. The Three-Tier Memory Hierarchy

```
+========================================================================+
|                       AGENT ORCHESTRATION LAYER                         |
+========================================================================+
         |                                  |                   ^
   [Task Scoped]                     [Turn Scoped]              | [Context
         |                                  |                      Injection]
         v                                  v                   |
+-------------------+             +-------------------+         |
| TIER 1: WORKING   |             | TIER 2: SESSION   |         |
| - Key-value store |             | - Sliding window  |         |
| - Plan hypotheses |             | - Turn compression|         |
| - Volatile state  |             | - Summary bullets |         |
+-------------------+             +-------------------+         |
         |                                  |                   |
         v (Task Finish)                    v (Archive)         |
+-------------------------------------------------------+       |
| TIER 3: PERSISTENT LONG-TERM REPOSITORY               |-------+
| - SQLite3 FTS5 Virtual Table (Full-Text BM25)         |
| - Category Partitioning (Arch, Preferences, Bugs)     |
| - Contradiction & Supersession Resolution             |
| - Hard Token Quotas & Dynamic Pruning                 |
+-------------------------------------------------------+
```

### Tier 1: Working Memory (Scratchpad)
- **Scope**: Active task or sub-objective lifecycle.
- **Persistence**: In-memory dictionary or ephemeral scratch file.
- **Purpose**: Tracks transient intermediate calculations, unverified tool outputs, temporary directory paths, and active hypothesis steps.
- **Disposal**: Cleared immediately when the task transitions to a terminal state (`COMPLETED`, `FAILED`, or `CANCELLED`). Prevents cross-task state leakage.

### Tier 2: Session Memory (Conversation Buffer)
- **Scope**: Current active user session or session transcript.
- **Persistence**: Fast sliding queue (e.g. max 30 turns).
- **Compression**: As the turn count exceeds 20 turns, older turns (turns 1 through 15) are distilled by an algorithmic summarizer into concise, factual markdown bullet points. The 10 most recent turns are retained verbatim to preserve conversational nuance.
- **Disposal**: Flushed upon session termination or user restart. Key decisions are exported to Tier 3.

### Tier 3: Persistent Long-Term Memory (Knowledge Substrate)
- **Scope**: Perpetual across restarts, projects, and agent sessions.
- **Persistence**: Local SQLite database with FTS5 extension.
- **Structure**: Strongly typed records indexed with metadata: `id`, `category`, `title`, `content`, `tags`, `project`, `importance`, `created_at`, `updated_at`, `superseded_by`.
- **Integrity**: Subject to semantic deduplication and contradiction analysis before write.

---

## 3. Data Flow: Ingestion, Retrieval, and Eviction

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Agent as Agent Runtime
    participant Memory as Memory Adapter
    participant FTS as SQLite FTS5 DB

    User->>Agent: Prompt: "Refactor auth using argon2 instead of bcrypt"
    Agent->>Memory: detect_duplicate_or_contradiction("Password Hashing", "argon2")
    Memory->>FTS: Search existing records for category="Architecture"
    FTS-->>Memory: Found ID #42: "Password Hashing: bcrypt"
    Memory-->>Agent: Contradiction Detected! ID #42 contradicts new instruction
    Agent->>Memory: store_memory(title="Password Hashing", content="argon2", supersedes=42)
    Memory->>FTS: UPDATE record 42 (status="superseded"); INSERT new record
    Agent->>Memory: assemble_prompt_context(query="auth", budget=1500)
    Memory->>FTS: BM25 search across active memories
    FTS-->>Memory: Top ranked memories within token quotas
    Memory-->>Agent: Injected context block
    Agent->>User: Executes task with updated, non-contradictory context
```

---

## 4. Key Architectural Guarantees

1. **Deterministic Bounded Context**: Context injection cannot exceed configured token limits. The token budgeter enforces hard cutoffs using character-to-token ratios or tokenizer encoders.
2. **Deterministic Recall**: Exact technical tokens (e.g., error codes `EACCES`, flags `--no-verify`, function names `verify_token()`) are indexed losslessly in FTS5, avoiding semantic hallucination typical of pure embedding models.
3. **Auditability**: Every memory entry is an inspectable row in SQLite. Developers can view, edit, or delete memories with standard SQLite CLI or GUI tools.
