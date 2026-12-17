# Installation Guide: Anthropic Claude Code

This guide explains how to install and activate **Agent Memory Engineering** within Anthropic Claude Code.

---

## Method 1: Local Plugin Installation (Recommended)

1. **Create the Plugin Directory**:
   In your workspace root or global Claude configuration directory (`~/.claude/plugins/`), create a directory:
   ```bash
   mkdir -p .claude/plugins/agent-memory-engineering
   ```

2. **Copy Package Assets**:
   Copy the `agent-memory-engineering` files into the directory:
   ```bash
   cp -r path/to/agent-memory-engineering/* .claude/plugins/agent-memory-engineering/
   ```

3. **Verify Plugin Recognition**:
   In your Claude Code session, run:
   ```bash
   claude plugin list
   ```
   Ensure `agent-memory-engineering` appears with status `active`.

---

## Method 2: Project Rules & Skills Integration

If running Claude Code with custom workspace skills:

1. Copy `SKILL.md` into your `.claude/skills/` directory:
   ```bash
   mkdir -p .claude/skills/agent-memory-engineering
   cp SKILL.md .claude/skills/agent-memory-engineering/
   cp -r references examples .claude/skills/agent-memory-engineering/
   ```

2. Add the trigger instruction to `CLAUDE.md` in the repository root:
   ```markdown
   ## Memory Guidelines
   - Consult `.claude/skills/agent-memory-engineering/SKILL.md` before starting multi-step architectural refactoring.
   - When encountering recurring bugs or establishing new project standards, store persistent memory entries following the schema in `.claude/skills/agent-memory-engineering/examples/memory-schema.json`.
   ```

---

## Verification

Ask Claude Code:
> "What is our configured memory budget strategy and how do we resolve memory contradictions?"

Claude should cite the 3-tier hierarchy, category quotas, and FTS5 supersession rules defined in this skill.
