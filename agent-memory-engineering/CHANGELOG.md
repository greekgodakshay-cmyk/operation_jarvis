# Changelog

All notable changes to the **Agent Memory Engineering** skill package will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-11-18

### Added
- **Initial Public Product Release**: Commercial standalone package prepared for AI agent skill marketplaces (Agensi.io, ClawHub).
- **Core Architecture Documentation**:
  - Three-tier memory hierarchy specification (Working, Session, Persistent Long-Term).
  - SQLite FTS5 database schema design with virtual table support and BM25 relevance ranking.
  - Category-based token quota management and dynamic prompt context injection algorithms.
  - Deterministic duplicate detection and contradiction/supersession engine.
- **Universal Marketplace Manifests**:
  - `manifest.json` adhering to the Agensi.io agent skill marketplace schema.
  - `plugin.json` compatible with Claude Code, Cursor, and Codex plugin loaders.
- **Reference Schemas & Examples**:
  - `memory-schema.json`: Strict JSON schema for categorized memory records.
  - `configuration.example.json`: Production category budget configuration template.
  - `example-workflow.md`: Complete end-to-end trace showing memory ingestion, retrieval, injection, and task execution.
- **Cross-Platform Installation Guides**:
  - Step-by-step installation instructions for Anthropic Claude Code, Cursor IDE, GitHub Copilot, and Generic Python/Node Agent Runtimes.
- **Quality Assurance & Verification**:
  - `test-checklist.md`: 10-point deployment readiness checklist.
  - `example-test-cases.md`: Reproducible test scenarios validating FTS5 queries, budget truncation, and supersession logic.
- **Security & Privacy Safeguards**:
  - Path jailing guidelines to protect host filesystem integrity.
  - Integrated regex secret redaction protecting API keys, bearer tokens, and credentials.
