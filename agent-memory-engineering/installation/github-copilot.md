# Installation Guide: GitHub Copilot & Copilot Workspace

This guide outlines how to configure **Agent Memory Engineering** for GitHub Copilot CLI, Chat, and Copilot Workspace.

---

## Workspace Custom Instructions

GitHub Copilot supports repository-level instructions via `.github/copilot-instructions.md`.

1. Create or edit `.github/copilot-instructions.md`:
   ```bash
   mkdir -p .github
   touch .github/copilot-instructions.md
   ```

2. Add the following directives to `.github/copilot-instructions.md`:
   ```markdown
   ## Agent Memory & Architectural Invariants
   This repository uses structured, categorized persistent memory for architectural rules.
   - When suggesting new implementations or refactoring existing modules, adhere to the architectural invariants documented in `skills/agent-memory-engineering/references/architecture.md`.
   - Never generate code that conflicts with recorded active decisions.
   - If a proposed change modifies an established convention, explicitly highlight the contradiction and suggest a supersession record following `skills/agent-memory-engineering/examples/memory-schema.json`.
   ```

3. Place the `agent-memory-engineering` folder into `.github/skills/` or `skills/agent-memory-engineering`.

---

## Copilot CLI Integration

When using GitHub Copilot in the terminal (`gh copilot`), alias common memory verification scripts:

```bash
# Add to your .bashrc / PowerShell profile:
alias memory-audit="python skills/agent-memory-engineering/tests/test_memory_verification.py"
```
