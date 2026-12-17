# Installation Guide: Cursor IDE

This guide details how to integrate **Agent Memory Engineering** into Cursor IDE using `.cursorrules` or `.cursor/rules/`.

---

## Option A: Modular MDC Rule (.cursor/rules/)

Cursor supports modular markdown rules (`.mdc` files). This is the cleanest approach.

1. Create directory `.cursor/rules/`:
   ```bash
   mkdir -p .cursor/rules
   ```

2. Create `.cursor/rules/agent-memory.mdc`:
   ```markdown
   ---
   description: Enforces persistent multi-tier memory and category budgeting for AI agent actions
   globs: *
   alwaysApply: true
   ---

   # Persistent Memory Architecture
   You have access to persistent local project memory engineered via SQLite FTS5.
   Follow the rules specified in `skills/agent-memory-engineering/SKILL.md`:
   - Categorize all new decisions into: architecture_decisions, user_preferences, project_conventions, error_resolutions, or active_context.
   - Enforce the 2,000 token maximum memory budget on context injection.
   - Run contradiction detection before updating established conventions.
   ```

3. Place the `agent-memory-engineering` folder into `.cursor/skills/` or `skills/`.

---

## Option B: Legacy .cursorrules Configuration

If using a root `.cursorrules` file, append the following block:

```markdown
# AGENT MEMORY RULES
1. Respect persistent memory boundaries: Working (ephemeral), Session (rolling buffer), and Long-Term (SQLite FTS5).
2. When answering complex questions, query local memory before guessing codebase architecture.
3. Reference `skills/agent-memory-engineering/examples/memory-schema.json` whenever asked to store, summarize, or audit persistent project rules.
```
