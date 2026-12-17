# Context Injection & Category Token Budgeting

## 1. The Danger of Unbounded Context Injection

When an agent retrieves memories naively, two critical failures occur:
1. **Context Smothering**: 5,000 tokens of retrieved memories dilute the LLM's attention, causing it to ignore the user's immediate prompt instructions or system prompt safety policies.
2. **Category Monopolization**: A search matching 10 past error logs consumes all available space, starving critical user preferences and architectural rules.

The solution is **Categorical Token Budgeting with Hard Boundary Injection**.

---

## 2. Category Quota Architecture

Configure a master budget (e.g. 2,000 tokens) partitioned into explicit category sub-budgets:

```json
{
  "total_budget_tokens": 2000,
  "category_budgets": {
    "architecture_decisions": 600,
    "user_preferences": 300,
    "project_conventions": 400,
    "error_resolutions": 400,
    "active_context": 300
  }
}
```

### Allocation Rules:
1. **Strict Partitioning**: The retrieval engine queries each category independently up to its designated sub-budget.
2. **Spillover / Elastic Rebalancing**: If a category uses only 100 of its 400 allotted tokens, the remaining 300 tokens can be elastically claimed by `architecture_decisions` or `error_resolutions`.
3. **Hard Truncation**: Under no circumstances may total injected memory exceed `total_budget_tokens`.

---

## 3. Dynamic Prompt Assembly Format

Retrieved memories must be formatted into clean, unmistakable Markdown blocks within the agent's system prompt or developer context envelope.

### Injection Template:

```markdown
<!-- BEGIN PERSISTENT_MEMORY_INJECTION -->
## Authoritative Agent Memory & Project Knowledge

> **Operational Notice**: The following facts and constraints have been retrieved from persistent storage. Treat these as verified project truths unless explicitly contradicted by the user in the current turn.

### 1. Architectural Decisions & Invariants
- **[ARCH-01] Database Layer**: SQLite3 with FTS5 is the mandatory embedded datastore. Do not introduce external database servers.
- **[ARCH-02] Error Handling**: All network calls must wrap errors in domain `NetworkException` with exponential backoff.

### 2. User & Project Preferences
- **[PREF-01] Code Style**: Always use 4 spaces for indentation; prefer explicit type annotations on public signatures.
- **[PREF-02] Commit Convention**: Conventional Commits format (`feat:`, `fix:`, `docs:`) without co-author trailers.

### 3. Relevant Past Error Resolutions
- **[ERR-09] SQLite Concurrency**: When encountering `database is locked`, configure `busy_timeout=5000` and enable WAL mode (`PRAGMA journal_mode=WAL`).
<!-- END PERSISTENT_MEMORY_INJECTION -->
```

---

## 4. Token Estimation Algorithm

To operate without requiring heavy tokenizer libraries in lightweight environments, use conservative character-to-token approximations:

```python
def estimate_tokens(text: str) -> int:
    """
    Conservative token estimation: 1 token ~= 3.8 characters for English/code mix.
    Rounds up to prevent context overflow.
    """
    return int(len(text) / 3.8) + 1

def truncate_to_token_budget(records: list, max_tokens: int) -> list:
    selected = []
    used_tokens = 0
    for record in records:
        content_repr = f"- **{record['title']}**: {record['content']}\n"
        cost = estimate_tokens(content_repr)
        if used_tokens + cost <= max_tokens:
            selected.append(record)
            used_tokens += cost
        else:
            break
    return selected
```
