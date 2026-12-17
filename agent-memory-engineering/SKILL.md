---
name: agent-memory-engineering
description: Multi-tier persistent memory architecture for AI coding agents, providing working memory scratchpads, compressed sliding session buffers, SQLite FTS5 hybrid retrieval, category token budgets, and contradiction/supersession detection.
author: JARVIS Systems Architecture
version: 1.0.0
license: Commercial / Custom
tags: [memory, sqlite-fts5, retrieval, context-engineering, claude-code, cursor, copilot, agents]
---

# Agent Memory Engineering

## 1. What Problem This Solves

Autonomous AI agents and coding assistants face four fundamental memory bottlenecks:
1. **Context Window Exhaustion & Bloat**: Naively stuffing chat history into prompt context degrades LLM reasoning, escalates API costs, and slows turn-around time.
2. **Cross-Session Amnesia**: Standard LLM sessions reset upon restart, losing architectural decisions, user preferences, and discovered bugs.
3. **Knowledge Contradictions**: As projects evolve, old rules conflict with new patterns. Without deterministic supersession, agents oscillate between outdated and current practices.
4. **Token Budget Starvation**: Without categorized allocation, high-volume logs or documentation crowd out critical architectural instructions and active constraints.

**Agent Memory Engineering** solves these challenges by establishing a three-tier, zero-cloud memory substrate:
- **Tier 1 — Working Memory**: Volatile, task-scoped scratchpad for step outputs, intermediate plan states, and candidate hypotheses. Cleaned on task completion.
- **Tier 2 — Session Memory**: Ephemeral sliding conversation buffer with structured markdown compression (keeping recent turns verbatim while summarizing older exchanges).
- **Tier 3 — Persistent Long-Term Memory**: Structured, categorized repository powered by standard SQLite with FTS5 full-text indexing, BM25 scoring, category token quotas, and automated duplicate/supersession detection.

---

## 2. When to Use This Skill

Activate this skill when:
- Designing or initializing an AI agent runtime that must persist context across restarts.
- Designing prompt context injection to guarantee high-signal retrieval under strict token caps.
- Auditing existing agent memory systems that suffer from hallucination, stale rules, or memory duplication.
- Configuring coding agents (Claude Code, Cursor, Windsurf, Copilot, LangChain, Autogen) to store and query project-specific decisions without third-party cloud vector vendor lock-in.

---

## 3. Core Architectural Principles

```
+-------------------------------------------------------------------------+
|                              AGENT RUNTIME                              |
+-------------------------------------------------------------------------+
                                     |
               +---------------------+---------------------+
               |                     |                     |
               v                     v                     v
       [ Tier 1: Working ]   [ Tier 2: Session ]   [ Tier 3: Long-Term ]
       - Task scratchpad     - Recent turns        - SQLite FTS5 store
       - Ephemeral keys      - Compact summary     - Category budgets
       - Auto-cleared        - 30-message window   - Supersession engine
               |                     |                     |
               +---------------------+---------------------+
                                     |
                                     v
                       [ Context Injection Engine ]
                       - Enforces Token Budgets (e.g. 2000 tok)
                       - Priority-ranked Category Injection
                       - Freshness & Relevance Scoring
```

1. **Zero External Cloud Dependencies**: Built entirely on standard SQLite FTS5 (available in all modern Python runtimes). No Pinecone, Milvus, or paid SaaS required.
2. **Deterministic Category Budgets**: Memory is partitioned into explicit categories (e.g., `Architecture`, `UserPreferences`, `ProjectConventions`, `PastErrors`), each with strict token caps.
3. **Contradiction & Supersession Resolution**: When a new memory shares keywords or semantic purpose with an existing memory, the system updates or marks the predecessor as `superseded`, preventing stale conflicting rules.
4. **Security by Default**: Excludes credentials, API keys, private tokens, and unredacted personal identifiers through integrated redaction and category sandboxing.

---

## 4. Quick Workflow Guide

### Step 1: Storage Bootstrapping
Initialize an SQLite database with FTS5 virtual tables enabled. Define categorized buckets and schema constraints.
*See [references/memory-storage.md](references/memory-storage.md) and [examples/memory-schema.json](examples/memory-schema.json).*

### Step 2: Multi-Tier Memory Operations
- **Write**: Before writing, run duplicate and contradiction checks (`detect_duplicate_or_contradiction`). If a direct conflict exists, record with `supersedes_id`.
- **Retrieve**: Formulate queries using BM25 ranking over FTS5 with category-based filtering.
- **Inject**: Format retrieved items into concise Markdown blocks adhering to the context budget.
*See [references/retrieval.md](references/retrieval.md) and [references/context-injection.md](references/context-injection.md).*

### Step 3: Lifecycle Management
- Clear Tier 1 working memory on task terminal state (`COMPLETED` / `FAILED`).
- Compress Tier 2 session memory when turn count exceeds 30.
- Periodically vacuum and optimize Tier 3 FTS5 indexes.

---

## 5. Reference Documentation

- [Architecture Deep Dive](references/architecture.md)
- [Storage Engine & Schema](references/memory-storage.md)
- [Hybrid Retrieval Strategies](references/retrieval.md)
- [Context Injection & Budgeting](references/context-injection.md)
- [Security, Privacy & Redaction](references/security.md)

---

## 6. Installation & Platform Integrations

- [Claude Code Installation](installation/claude-code.md)
- [Cursor IDE Installation](installation/cursor.md)
- [GitHub Copilot Installation](installation/github-copilot.md)
- [Generic Agent Runtimes (Python/Node)](installation/generic-agents.md)

---

## 7. Testing & Quality Checklist

- [Verification Checklist](tests/test-checklist.md)
- [Example Test Cases & Benchmarks](tests/example-test-cases.md)
