# PUBLIC CANDIDATES REPORT — OPERATION JARVIS

**Audit Timestamp**: 2026-11-18  
**Auditor**: Senior Software Architect & DevSecOps Engineer  
**Classification Level**: Level B — PUBLIC SELECTIVELY (Publish After Sanitization)

---

## 1. Executive Summary

This report evaluates files and modules within `operation_jarvis` that represent high engineering value, original architectural contributions, and reusable templates suitable for selective public release in `operation-jarvis-public/`. 

A total of **258 files** fall into this classification. Before any of these candidates are released to a public repository, they must undergo automated path and credential sanitization to replace personal directories (`C:\Users\Akshay aravind .rv\...`) and operator emails (`greekgodakshay@gmail.com`) with clean environment variables and generic place-holders.

---

## 2. Detailed Candidate Inventory

### 2.1 Architecture & Technical Documentation
High-value technical specifications documenting the runtime design, security models, and verification loops.

| Exact Path | Classification | Reason | Recommended Action | Human Approval Required |
| :--- | :--- | :--- | :--- | :--- |
| `ARCHITECTURE.md` | PUBLIC SELECTIVE | Comprehensive architectural design document | Sanitize internal file paths and include in `docs/architecture-overview.md`. | Yes |
| `SECURITY_MODEL.md` | PUBLIC SELECTIVE | Rigorous description of 3-tier policy model and sandboxing | Sanitize and publish in `docs/security-overview.md`. | Yes |
| `README.md` (Root) | PUBLIC SELECTIVE | System overview, agent role definitions, and operational specs | Adapt into `operation-jarvis-public/README.md`. | Yes |
| `MEMORY_INTEGRATION.md` | PUBLIC SELECTIVE | Technical guide to SQLite FTS5 multi-tier memory integration | Serves as foundation for the standalone memory skill. | Yes |
| `READ_ONLY_INTERNET_ARCHITECTURE.md` | PUBLIC SELECTIVE | Design document for zero-footprint web intelligence gateway | Publish as a reference architecture doc. | Yes |
| `OPEN_INTELLIGENCE_POLICY.md` | PUBLIC SELECTIVE | Data privacy, telemetry avoidance, and local execution policy | Publish in `docs/` as public open governance policy. | No |
| `SECURE_EXECUTION_POLICY.md` | PUBLIC SELECTIVE | Policy rule definitions for tool authorization levels | Publish in `docs/` alongside security templates. | No |
| `COMPATIBILITY_MATRIX.md` | PUBLIC SELECTIVE | Hardware, OS, and LLM compatibility benchmarks | Sanitize host paths and publish as hardware guide. | No |
| `TROUBLESHOOTING.md` | PUBLIC SELECTIVE | Practical diagnostics guide for SQLite locks, port collisions, VRAM errors | Sanitize and publish in public repo root. | No |

---

### 2.2 Reusable Core Infrastructure Components
Original, highly modular utility modules that contain zero proprietary trade secrets.

| Exact Path | Classification | Reason | Recommended Action | Human Approval Required |
| :--- | :--- | :--- | :--- | :--- |
| `core/json_repair.py` | PUBLIC SELECTIVE | Deterministic LLM tool-calling JSON repair engine | Package as a public utility in `operation-jarvis-public/examples/`. | No |
| `core/temporal.py` | PUBLIC SELECTIVE | Authoritative host OS temporal awareness anchor | Publish as a reusable agent context helper. | No |
| `core/types.py` | PUBLIC SELECTIVE | Domain types, enums, TaskRecord, and Step schemas | Sanitize internal path fields and publish as agent type definitions. | Yes |

---

### 2.3 Sanitized Configuration & Policy Templates
Templates enabling third-party developers to adopt JARVIS architectural patterns.

| Exact Path | Classification | Reason | Recommended Action | Human Approval Required |
| :--- | :--- | :--- | :--- | :--- |
| `.env.example` | PUBLIC SELECTIVE | Environment configuration template | Replace local paths with generic `./workspace` paths in `templates/environment-template.env`. | Yes |
| `JARVIS_CAPABILITY_REGISTRY.json` | PUBLIC SELECTIVE | Schema defining all registered tools and parameter signatures | Sanitize absolute file paths and publish as tool manifest example. | Yes |
| `templates/agent-policy-template.json` | PUBLIC SELECTIVE | 3-tier permission gateway rule definitions | Publish in `operation-jarvis-public/templates/`. | No |

---

### 2.4 Frontend Web Dashboard Assets
The lightweight HTML/CSS/JavaScript web monitoring interface.

| Exact Path | Classification | Reason | Recommended Action | Human Approval Required |
| :--- | :--- | :--- | :--- | :--- |
| `static/dashboard/index.html` | PUBLIC SELECTIVE | Real-time agent monitoring dashboard UI | Sanitize default WebSocket/API endpoints and publish. | No |
| `static/dashboard/style.css` | PUBLIC SELECTIVE | Cyberpunk/HUD dark-mode CSS styling | Clean, original design; safe to publish under Apache 2.0. | No |
| `static/dashboard/app.js` | PUBLIC SELECTIVE | Frontend WebSocket event handling and task rendering | Verify no hardcoded credentials or API keys; publish. | Yes |

---

### 2.5 Reproducible Evaluation & Benchmark Suites
Evaluation scripts and held-out test datasets demonstrating agent reliability.

| Exact Path | Classification | Reason | Recommended Action | Human Approval Required |
| :--- | :--- | :--- | :--- | :--- |
| `evals/tool_selection_heldout.jsonl` | PUBLIC SELECTIVE | 50 held-out tool selection test prompts and expected calls | Verify prompts contain no private client data; publish. | Yes |
| `evaluation/rag_evaluator.py` | PUBLIC SELECTIVE | Offline RAG evaluation benchmark harness | Publish under Apache 2.0 in `evaluation/`. | No |
| `evaluation/comprehensive_test_harness.py` | PUBLIC SELECTIVE | Multi-agent execution benchmark harness | Sanitize host paths and publish. | Yes |

---

## 3. Sanitization Protocol Before Publishing

Before moving any candidate file from `operation_jarvis` to `operation-jarvis-public`:
1. **Automated Path Scrub**: Replace all instances of `C:\Users\Akshay aravind .rv` with standard placeholders (e.g. `./workspace`, `~/.agent_home`).
2. **Email Masking**: Replace `greekgodakshay@gmail.com` with `developer@example.com`.
3. **Internal Port & Host Scrub**: Ensure default API URLs point to `http://localhost:8000` rather than internal LAN IP addresses.
4. **License Header Inspection**: Prepend standard Apache 2.0 copyright notices to all published code files.
