# Agent Memory Engineering Skill

> **Enterprise-grade, zero-cloud persistent memory architecture for autonomous AI agents and coding assistants.**

[![License: Custom](https://img.shields.io/badge/License-Commercial%20%2F%20Custom-blue.svg)](LICENSE)
[![Version: 1.0.0](https://img.shields.io/badge/Version-1.0.0-green.svg)](CHANGELOG.md)
[![Platform: Claude Code | Cursor | Copilot | Antigravity](https://img.shields.io/badge/Platform-Multi--Agent-orange.svg)](installation/generic-agents.md)

---

## Overview

**Agent Memory Engineering** is an independently installable AI agent skill designed for marketplace distribution (e.g. Agensi.io, ClawHub, Skillet) and developer integration. It endows autonomous agents with reliable, multi-tier long-term recall without cloud vector database costs, token bloat, or context pollution.

Originally distilled from high-reliability autonomous agent runtime patterns, this skill decouples memory engineering into clean architectural principles, standardized JSON schemas, SQLite FTS5 queries, and universal installation hooks.

---

## Key Features

1. **Three-Tier Memory Hierarchy**:
   - **Tier 1 (Working)**: Fast in-memory key-value scratchpad for multi-step task execution.
   - **Tier 2 (Session)**: Rolling conversation buffer with deterministic markdown compression.
   - **Tier 3 (Persistent Long-Term)**: High-speed SQLite FTS5 index with BM25 ranking and categorical token partitioning.
2. **Category Budget Management**:
   Prevents one category (e.g., massive code logs) from starving other essential knowledge (such as user preferences or architectural boundaries).
3. **Contradiction & Supersession Engine**:
   Automatically detects conflicting or updated guidance, retiring obsolete instructions and maintaining a clean, authoritative memory graph.
4. **Zero Vendor Lock-in & Privacy Safe**:
   Runs 100% locally using standard SQLite3. Zero telemetric leakage, zero external cloud dependencies, built-in secret redaction.

---

## Directory Layout

```
agent-memory-engineering/
├── SKILL.md                          # Primary agent skill entrypoint & triggers
├── README.md                         # Package documentation
├── LICENSE                           # Commercial / source-available license terms
├── CHANGELOG.md                      # Release and iteration history
├── manifest.json                     # Agensi.io & Agent Marketplace manifest
├── plugin.json                       # Claude Code & Codex plugin manifest
├── references/                       # In-depth architectural guides
│   ├── architecture.md               # 3-tier lifecycle and data flow
│   ├── memory-storage.md             # SQLite FTS5 tables & schema design
│   ├── retrieval.md                  # Keyword + semantic hybrid search algorithms
│   ├── context-injection.md          # Dynamic prompt assembly & token budgeting
│   └── security.md                   # Path jailing, secret redaction, and sanitization
├── examples/                         # Reference implementations & schemas
│   ├── memory-schema.json            # JSON schema for persistent memories
│   ├── configuration.example.json    # Category quota & database configuration
│   └── example-workflow.md           # End-to-end task execution walkthrough
├── installation/                     # Cross-platform deployment instructions
│   ├── claude-code.md                # Setup for Anthropic Claude Code
│   ├── cursor.md                     # Setup for Cursor IDE (.cursorrules / agent)
│   ├── github-copilot.md             # Setup for GitHub Copilot Workspace
│   └── generic-agents.md             # Integration guide for Python / LangChain
└── tests/                            # Validation & regression test suites
    ├── test-checklist.md             # Pre-deployment verification checklist
    └── example-test-cases.md         # Reproducible test cases with expected outputs
```

---

## Quick Start

### 1. Install into Your Agent Workspace

For **Claude Code**:
```bash
# Add to your project skills folder
mkdir -p .claude/skills/agent-memory-engineering
cp -r path/to/agent-memory-engineering/* .claude/skills/agent-memory-engineering/
```

For **Cursor**:
Include the skill reference in `.cursorrules` or `.cursor/rules/agent-memory.mdc`:
```markdown
Read and apply guidelines from: .cursor/skills/agent-memory-engineering/SKILL.md
```

### 2. Configure Token Budgets

Copy `examples/configuration.example.json` to your agent workspace:
```json
{
  "storage_backend": "sqlite_fts5",
  "database_path": "./storage/agent_memory.db",
  "category_budgets": {
    "architecture_decisions": 600,
    "user_preferences": 300,
    "project_conventions": 400,
    "error_resolutions": 400,
    "active_context": 300
  },
  "max_total_context_tokens": 2000
}
```

---

## Compatibility

- **Python**: 3.9+
- **Database**: SQLite 3.35+ (with FTS5 support built-in)
- **Agent Frameworks**: Claude Code, Cursor, GitHub Copilot, Windsurf, LangChain, AutoGen, CrewAI, Custom Python/Node Runtimes.

---

## Support & Commercial Licensing

This package is prepared for commercial distribution on AI skill marketplaces such as [Agensi.io](https://agensi.io). For commercial multi-seat licensing or enterprise customization, see [LICENSE](LICENSE).
