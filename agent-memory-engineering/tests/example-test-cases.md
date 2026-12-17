# Example Test Cases & Benchmarks

This document provides reproducible test cases to validate the correctness and performance of the memory implementation.

---

## Test Case 1: FTS5 Exact Symbol & Keyword Recall

### Objective:
Verify that exact technical symbols (which typical embedding models fail to retrieve) are recalled accurately via FTS5.

### Steps:
1. Insert test memory:
   ```json
   {
     "category": "error_resolutions",
     "title": "ENOSPC File Watcher Fix",
     "content": "When encountering Error: ENOSPC: System limit for number of file watchers reached, run sysctl -w fs.inotify.max_user_watches=524288."
   }
   ```
2. Query with raw symbol: `query = "ENOSPC"`
3. **Expected Result**: The record is returned as Rank 1 with an Okapi BM25 score < -1.0.

---

## Test Case 2: Contradiction & Supersession

### Objective:
Verify that updating an established rule marks the old rule as superseded and does not leak it into future context.

### Steps:
1. Insert memory #1:
   - **Title**: `API Auth Strategy`
   - **Content**: `Use JWT tokens passed in the Authorization: Bearer header.`
2. Trigger update with conflicting instruction:
   - **Title**: `API Auth Strategy`
   - **Content**: `Use HttpOnly Session Cookies. Discontinue JWT tokens.`
3. Inspect database:
   - Memory #1 must have `status = 'superseded'`.
   - Memory #2 must have `status = 'active'` and `superseded_by = '<id-of-mem-1>'`.
4. Run context assembly query for `"auth"`:
   - **Expected Result**: Only Memory #2 is returned. Memory #1 is absent.

---

## Test Case 3: Token Budget Enforcement

### Objective:
Verify that a low token budget cuts off retrieval cleanly without exceeding limits.

### Steps:
1. Insert 5 memory records, each approximately 150 tokens in length (total ~750 tokens).
2. Request context assembly with `token_budget = 350`.
3. Count tokens in the generated markdown block.
4. **Expected Result**: Exactly 2 records are included (~300 tokens). The 3rd record is omitted because including it would exceed the 350-token ceiling.

---

## Performance Benchmark Standard

On an entry-level workstation (e.g. 4-core CPU, standard NVMe SSD):
- **Insert latency**: < 4 ms per record.
- **Query latency (FTS5 BM25 over 10,000 records)**: < 2.5 ms.
- **Database disk footprint**: ~2.8 MB per 5,000 detailed memory entries.
- **Context assembly latency**: < 1.0 ms.
