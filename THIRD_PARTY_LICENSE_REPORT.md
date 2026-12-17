# THIRD-PARTY LICENSE & ATTRIBUTION REPORT — OPERATION JARVIS

**Audit Timestamp**: 2026-11-18  
**Auditor**: Senior IP-Conscious Repository Maintainer & Open Source Legal Compliance Auditor  
**Scope**: Full repository third-party code, embedded submodules, evaluation repos, and runtime libraries

---

## 1. Executive Summary

Operation JARVIS utilizes several permissive open-source packages for security analysis, document parsing, benchmarking, and runtime utilities. All incorporated packages operate under permissive licenses (**Apache 2.0**, **MIT**, or **BSD**). No viral copyleft licenses (**GPL v2/v3**, **AGPL**) were discovered in runtime dependencies.

Importantly, the standalone commercial product **`agent-memory-engineering`** was authored as 100% clean-room, original code utilizing only the Python standard library (`sqlite3`, `json`, `uuid`, `re`). It contains zero third-party proprietary or open-source dependencies, ensuring clean commercial title and zero attribution burden for skill purchasers.

---

## 2. Inventory of External Code & Licenses

### 2.1 Embedded Tools in `external_skills/`

| Package / Directory | Upstream Author / Organization | Upstream License | Distribution Strategy & Obligations |
| :--- | :--- | :--- | :--- |
| `external_skills/bandit` | PyCQA Contributors | Apache License 2.0 | Retain locally. If distributed, must retain copyright notice, copy of Apache 2.0 license, and state any modifications. |
| `external_skills/detect-secrets` | Yelp Inc. | Apache License 2.0 | Retain locally. Used as internal security auditing tool. Must retain Yelp copyright and Apache 2.0 NOTICE if redistributed. |
| `external_skills/markitdown` | Microsoft Corporation | MIT License | Retain locally. If redistributed as a binary/source package, include Microsoft copyright and MIT license text. |
| `external_skills/mcp-servers` | Anthropic PBC & Contributors | MIT License | Retain locally. Follow standard MIT attribution notice for MCP adapter interfaces. |
| `external_skills/vigil-llm` | deadbits / Vigil Contributors | Apache License 2.0 | Retain locally. Used for offline prompt injection eval tests. Retain Apache 2.0 notice. |

---

### 2.2 Benchmark & Evaluation Repositories in `data/repo_eval/`

These repositories were cloned strictly for benchmark evaluations and cross-tool comparisons:

| Directory | Upstream Repository | License | Distribution Status |
| :--- | :--- | :--- | :--- |
| `data/repo_eval/agent-reach` | agent-reach contributors | MIT | Private benchmark dataset. Do not redistribute. |
| `data/repo_eval/andrej-karpathy-skills` | Andrej Karpathy / Community | MIT | Private evaluation dataset. Exclude from public. |
| `data/repo_eval/anthropic-skills` | Anthropic PBC | Custom / MIT | Exclude from public repository. |
| `data/repo_eval/final_toolkit/engram` | engram contributors | MIT | Evaluated for memory patterns. Not copied into standalone skill. |
| `data/repo_eval/final_toolkit/tracelet` | tracelet contributors | MIT | Evaluated for tracing. Not copied into standalone skill. |
| `data/repo_eval/final_toolkit/agentdojo` | agentdojo contributors | MIT | Benchmark harness only. Do not redistribute. |
| `data/repo_eval/final_toolkit/skillet` | skillet contributors | MIT | Skill packaging research. |
| `data/repo_eval/final_toolkit/promptfoo` | promptfoo contributors | MIT | LLM prompt eval tool. |
| `data/repo_eval/final_toolkit/unslop` | unslop contributors | MIT | UI evaluation harness. |

---

### 2.3 Core Python Runtime Dependencies

| Library | Function in JARVIS | Upstream License | Compliance Notes |
| :--- | :--- | :--- | :--- |
| `pydantic` | Data validation & settings | MIT License | Permissive. No restrictions on commercial use. |
| `fastapi` | REST / WebSocket API server | MIT License | Permissive. Retain MIT copyright in third-party notice. |
| `uvicorn` | ASGI server | BSD 3-Clause | Permissive. Retain BSD copyright notice. |
| `httpx` | Async HTTP client for Ollama | BSD 3-Clause | Permissive. Retain BSD copyright notice. |
| `pytest` | Test runner | MIT License | Test-only dependency. |
| `sqlite3` | Master database & FTS5 engine | Public Domain | Unrestricted use worldwide. |

---

## 3. Commercial Product IP Cleanliness (`agent-memory-engineering`)

To ensure unencumbered commercial sale on marketplaces (such as Agensi.io):
1. **Clean-Room Implementation**: All documentation, architecture guides, schemas, and example adapters in `agent-memory-engineering/` were authored independently from first principles.
2. **Zero Third-Party Code Inclusion**: The package does NOT bundle code from `engram`, `mem0`, `chromadb`, or `langchain`.
3. **No Upstream License Clashes**: Because the skill uses standard SQL queries over native SQLite, purchasers have no third-party attribution obligations when integrating the skill into their agents.
