# INTELLECTUAL PROPERTY (IP) OWNERSHIP INVENTORY

**Audit Timestamp**: 2026-11-18  
**Auditor**: Senior IP-Conscious Repository Maintainer & AI Systems Architect  
**Scope**: Authorship provenance, patent eligibility screening, and marketplace legal risk assessment

---

## 1. Provenance & Ownership Classification

This inventory categorizes all components of Operation JARVIS into three distinct intellectual property buckets:
- **Category 1: 100% Original Work (Sole Proprietary Ownership)**
- **Category 2: Derivative & Integration Work (Integration Layer Owned, Upstream Licensed)**
- **Category 3: Third-Party Property (Retained Under Upstream Licenses)**

---

### Category 1: 100% Original Work (Sole Ownership)

The following components represent original engineering and software architecture developed specifically for Operation JARVIS:

| Component / Subsystem | Primary Files | Ownership Status | Commercial Packaging Potential |
| :--- | :--- | :--- | :--- |
| **Three-Tier Memory State Machine** | `registry/memory_adapter.py`, `agent-memory-engineering/*` | 100% Original | High (Launched as Standalone Product) |
| **Categorical Context Budget Engine** | `core/dynamic_planner.py`, `agent-memory-engineering/references/context-injection.md` | 100% Original | High (Core feature of Memory Skill) |
| **Deterministic JSON Tool-Call Repair** | `core/json_repair.py` | 100% Original | High (Marketplace Candidate #5) |
| **Evidence-Based Verification Loop** | `core/verification.py`, `core/self_correction.py` | 100% Original | High (Marketplace Candidate #5) |
| **Three-Tier Policy & Permission Gateway** | `security/policy_engine.py`, `security/command_validator.py`, `security/path_jail.py` | 100% Original | High (Marketplace Candidate #2) |
| **Dual-Model VRAM Lifecycle Controller** | `core/model_lifecycle.py`, `core/inference_queue.py` | 100% Original | High (Marketplace Candidate #4) |
| **Multi-Agent Orchestra Role Contracts** | `core/agent_orchestra.py` | 100% Original | Medium (Marketplace Candidate #3) |
| **Zero-Footprint Read-Only Web Gateway** | `core/freshness_router.py`, `registry/internet_gateway.py` | 100% Original | Medium |
| **Live Task Database State Machine** | `storage/task_db.py`, `storage/scheduler_db.py` | 100% Original | Internal Runtime Core |

---

### Category 2: Derivative & Integration Work

The following modules adapt or interface with external protocols, operating systems, or third-party daemons:

| Component | Source Files | Nature of IP Contribution | Underlying External Dependency |
| :--- | :--- | :--- | :--- |
| **MCP Adapter** | `registry/mcp_adapter.py` | Original client adapter implementing Anthropic's open MCP JSON-RPC protocol | Model Context Protocol Specification (MIT) |
| **Desktop Automation Adapter** | `registry/desktop_adapter.py`, `core/desktop_controller.py` | High-level execution manager wrapping OS accessibility trees | Windows UI Automation API & Vercel agent-desktop CLI |
| **Ollama LLM Client** | `core/llm_client.py` | Fault-tolerant HTTP streaming client with token counting and timeout recovery | Ollama HTTP REST API |
| **Document Intelligence Adapter** | `core/doc_intelligence.py`, `registry/document_tools.py` | Document ingestion and chunking wrapper | Microsoft MarkItDown (MIT) |
| **Security Auditing Tools** | `registry/security_tools.py` | Custom orchestrator integration wrapper | Yelp detect-secrets (Apache 2.0), PyCQA bandit (Apache 2.0) |

---

### Category 3: Third-Party Property

- Embedded third-party tools located in `external_skills/` (`bandit`, `detect-secrets`, `markitdown`, `mcp-servers`, `vigil-llm`).
- Cloned evaluation repositories in `data/repo_eval/`.
- All rights and copyrights in these packages remain with their respective upstream copyright holders.

---

## 2. Potentially Patent-Relevant Technical Innovations

The following architectural mechanisms exhibit novel, non-obvious engineering solutions that may be eligible for patent protection (or trade secret protection). A consultation with a qualified patent attorney is advised before public disclosure:

1. **Deterministic Multi-Tier Memory Contradiction Resolution**:
   - *Technical Innovation*: A method for managing autonomous agent long-term memory that combines full-text BM25 search over SQLite with categorical token quotas and automated backward supersession tracking. It solves the "competing obsolete instructions" failure mode in LLM agents without dense vector hallucination.
2. **Evidence-Based Forensic Self-Correction Loop**:
   - *Technical Innovation*: An autonomous agent execution mechanism that refuses to transition execution steps to completion without external cryptographic evidence (file hashes, subprocess exit codes, DOM mutation receipts), automatically routing malformed LLM tool call payloads through deterministic AST repair.
3. **Workstation VRAM-Aware Dual-Model Lifecycle Controller**:
   - *Technical Innovation*: An asynchronous inference queuing and memory eviction controller that orchestrates switching between small fast reasoning models and large dense models on consumer GPU hardware with bounded VRAM headroom.

---

## 3. Marketplace Legal Agreements Requiring Professional Review

Before listing products on commercial marketplaces like **Agensi.io**, the repository maintainer must review:

1. **Marketplace Seller Agreement & IP Assignment Clauses**:
   - Ensure the marketplace terms grant only a *license to distribute*, not an assignment of underlying copyright or patent rights.
2. **Warranty of Non-Infringement & Indemnification**:
   - Ensure seller representations do not expose the author to unlimited liability in the event an end-user misconfigures the memory engine or uses it with infringing content.
3. **Export Administration Regulations (EAR / ECCN)**:
   - Software containing cryptographic hashing (e.g. SHA-256 evidence hashing in `verification.py`) generally qualifies under Mass Market / Publicly Available exemptions (EAR99 or 5D002 ENC), but requires formal compliance verification prior to international commercial export.
