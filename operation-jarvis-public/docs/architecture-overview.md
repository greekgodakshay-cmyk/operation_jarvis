# Architecture Overview: Operation JARVIS Public Specification

## 1. System Vision & Design Philosophy

Operation JARVIS is an autonomous agent architecture built for verifiable execution, deterministic policy guardrails, and persistent multi-tier memory. The runtime operates primarily with local open-weights language models and modular tool registries.

### Foundational Principles:
1. **Local-First Execution**: Complete autonomy on workstation environments without obligatory external telemetry or proprietary cloud vector databases.
2. **Evidence-Based Verification**: No agent step is marked complete without forensic evidence (process exit codes, file existence, content hashes, or DOM states).
3. **Deterministic Safety**: High-risk system operations require explicit human approval via a structured token-gated policy gateway.
4. **Structured Multi-Tier Memory**: Long-term recall is organized via categorical SQLite FTS5 indexes with hard context token budgets.

---

## 2. Core Execution Lifecycle

The runtime processes objectives through a deterministic, observable multi-stage execution loop:

```
[ Objective Received ]
         |
         v
[ 1. Understand & Ingest ] ----> Query Host Temporal Anchor & Local Workspace Context
         |
         v
[ 2. Context Retrieval ] -------> Fetch Multi-Tier Memories (Working, Session, Long-Term FTS5)
         |
         v
[ 3. Dynamic Planning ] --------> Decompose into Verifiable Execution Steps with Dependencies
         |
         v
[ 4. Tool Execution Loop ] <----+
         |                      |
         v                      |
[ 5. Security Gateway ]         | (Self-Correction Loop on failure)
    - Level 1: Auto-Execute     |
    - Level 2: Human Approval   |
    - Level 3: Hard Block       |
         |                      |
         v                      |
[ 6. Result Observation ] ------+
         |
         v
[ 7. Verification Engine ] -----> Validate Hashes, File State, Exit Codes
         |
         v
[ 8. Memory & Trace Commit ] ---> Store New Lessons, Redact Credentials, Export Traces
         |
         v
[ Final Objective Report ]
```

---

## 3. Subsystem Breakdown

### 3.1 Planning Engine
- **Dynamic Planner**: Formulates sequential and parallel execution plans. Each step specifies:
  - Description and goal.
  - Required tools and parameters.
  - Preconditions and dependencies.
  - Explicit acceptance criteria.
- **Hierarchical Decomposition**: Breaks complex composite requests into independent execution subgraphs.

### 3.2 Capability Registry & Tool Dispatcher
- Provides a unified abstraction layer across diverse tool categories:
  - Filesystem & command tools (sandboxed).
  - Browser & web inspection adapters.
  - Document intelligence engines.
  - Persistent SQLite memory adapters.
  - External MCP (Model Context Protocol) servers.

### 3.3 Verification & Self-Correction
- **Evidence Verification**: Rejects ungrounded claims. If a tool writes a file, the verifier checks filesystem state and hash validity before advancing the plan.
- **Forensic Diagnosis**: When a tool call fails or produces malformed JSON, the self-correction engine repairs syntax errors, adjusts parameters, and retries with backoff.

### 3.4 Multi-Tier Memory Subsystem
- Integrates the standalone **Agent Memory Engineering** skill package:
  - Working Memory: In-memory task scratchpad.
  - Session Memory: Sliding window with markdown bullet compression.
  - Persistent Memory: Local SQLite FTS5 database with category token budgeting and duplicate supersession.
