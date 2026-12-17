# End-to-End Example Workflow: Ingestion, Retrieval, & Supersession

This walkthrough demonstrates how the **Agent Memory Engineering** skill operates across a multi-turn developer task.

---

## Scenario: Transitioning from Jest to Vitest

### Initial State in Database
The database contains an existing active memory:
- **ID**: `mem-001`
- **Category**: `project_conventions`
- **Title**: `Unit Testing Framework`
- **Content**: `Use Jest with ts-jest for running unit tests. Config is located at jest.config.ts.`
- **Status**: `active`

---

## Turn 1: Developer Requests Architecture Migration

### User Prompt:
> "We are migrating our unit tests from Jest to Vitest for speed. Update our test runner and save this convention."

### Step 1: Agent Pre-Query & Context Retrieval
The agent generates an FTS5 search for `"unit test runner vitest jest"`:
```sql
SELECT id, title, content FROM memories_fts WHERE memories_fts MATCH '"unit"* OR "test"* OR "runner"*';
```
Result returned to agent prompt:
```markdown
- [CONVENTION] Unit Testing Framework: Use Jest with ts-jest for running unit tests. Config is located at jest.config.ts. (ID: mem-001)
```

### Step 2: Conflict & Supersession Detection
The agent realizes the new instruction replaces the rule in `mem-001`.
Before writing the new rule, the agent calls the duplicate/contradiction checker:
```json
{
  "check": "detect_duplicate_or_contradiction",
  "title": "Unit Testing Framework",
  "content": "Use Vitest for all unit tests. Config is located at vitest.config.ts. Run tests with 'npm run test'.",
  "category": "project_conventions"
}
```
**Outcome**: A title collision is detected with `mem-001`. Because the content differs, the conflict resolution engine flags `CONTRADICTION_SUPERSEDE`.

### Step 3: Atomic Database Update
The memory manager executes a transaction:
1. Updates `mem-001`:
   - `status` -> `'superseded'`
   - `superseded_by` -> `'mem-002'`
2. Inserts new record `mem-002`:
   - **ID**: `mem-002`
   - **Category**: `project_conventions`
   - **Title**: `Unit Testing Framework`
   - **Content**: `Use Vitest for all unit tests. Config is located at vitest.config.ts. Run tests with 'npm run test'.`
   - **Status**: `active`

---

## Turn 2: Subsequent Turn / Next Session

Two days later, a developer prompts the agent:
> "Write a unit test for our new user profile validator."

### Dynamic Prompt Context Injection:
The agent runtime queries the memory store before synthesizing code. FTS5 retrieves active records only:

```markdown
<!-- BEGIN PERSISTENT_MEMORY_INJECTION -->
### Project Conventions
- **Unit Testing Framework**: Use Vitest for all unit tests. Config is located at vitest.config.ts. Run tests with 'npm run test'.
<!-- END PERSISTENT_MEMORY_INJECTION -->
```

### Result:
The agent automatically imports from `vitest` (`import { describe, it, expect } from 'vitest'`) rather than `jest`. It does not hallucinate obsolete configurations, because the superseded Jest memory was strictly excluded from context.
