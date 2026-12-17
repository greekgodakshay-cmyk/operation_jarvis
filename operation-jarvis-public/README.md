# Operation JARVIS (Public Distribution & Architecture)

> **Autonomous Local AI Agent Runtime & Production Engineering Architecture.**

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Status: Public Architecture & Skills](https://img.shields.io/badge/Status-Public%20Distribution-success.svg)](docs/architecture-overview.md)

---

## What is Operation JARVIS?

**Operation JARVIS** is a production-grade, zero-cloud autonomous AI agent runtime engineered for privacy, verifiable execution, and multi-tier persistent memory. Originally built to operate local open-weights language models (such as Qwen 2.5/3.5 and Bonsai 2-27B) on developer workstations, JARVIS combines autonomous hierarchical planning with deterministic security guardrails and cross-session knowledge retention.

This public repository hosts the public architecture specifications, security models, deployment templates, and independent commercial skills extracted from the private runtime.

---

## Repository Structure

```
operation-jarvis-public/
├── README.md                          # Repository overview & navigation
├── LICENSE                            # Apache 2.0 open-source framework license
├── docs/                              # System specifications & architecture
│   ├── architecture-overview.md       # High-level architecture and execution lifecycle
│   └── security-overview.md           # 3-tier policy model & sandboxing specifications
├── skills/                            # Distributable agent skills
│   └── agent-memory-engineering/      # Standalone persistent memory skill package
├── templates/                         # Configuration and security policy templates
│   ├── environment-template.env       # Sanitized environment configuration template
│   └── agent-policy-template.json     # 3-tier tool authorization policy template
└── examples/                          # Reference implementations & quickstarts
    └── quickstart_memory_agent.py     # Standalone Python script showing FTS5 memory in action
```

---

## Core System Highlights

### 1. Zero-Cloud Privacy & Network Isolation
Operation JARVIS operates without telemetry, proprietary cloud vector databases, or third-party tracking. All state machines, memory stores, and diagnostic logs run locally.

### 2. Multi-Tier Memory Engineering
Solves context amnesia and token bloat through categorized SQLite FTS5 full-text indexing, strict token budgets, and automated contradiction/supersession detection. Available as an independent skill in [`skills/agent-memory-engineering/`](skills/agent-memory-engineering/).

### 3. Three-Tier Security & Policy Gateway
- **Level 1 (Safe / Auto)**: Read-only queries, local search, non-destructive filesystem inspections.
- **Level 2 (Approval Required)**: Destructive file modifications, command executions, external network calls.
- **Level 3 (Strictly Blocked)**: System-critical directory access, shell formatting, credential leaks.

---

## Getting Started

1. Explore the [Architecture Overview](docs/architecture-overview.md).
2. Review the [Security Model](docs/security-overview.md).
3. Try the standalone memory skill: [Agent Memory Engineering](skills/agent-memory-engineering/README.md).
4. Run the reference agent script: `python examples/quickstart_memory_agent.py`.

---

## Licensing

- Framework documentation, templates, and examples are licensed under the [Apache License, Version 2.0](LICENSE).
- Individual commercial skills located in `skills/` may carry distinct marketplace license terms (see their respective `LICENSE` files).
