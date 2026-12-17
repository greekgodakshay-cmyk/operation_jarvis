# Hybrid Retrieval Strategies & Deduplication

## 1. Query Formulation & Preprocessing

Agent memory queries originate from diverse sources: user natural language prompts, active file names, compiler error stacks, or intermediate agent thoughts.
Before submitting a search to SQLite FTS5, the query must be sanitized and formatted:

### Sanitization Pipeline:
1. **Punctuation Stripping**: Remove characters that break FTS5 grammar (e.g. `(`, `)`, `:`, `"`, `*`, `^`, `{`, `}`) unless deliberately constructing an exact phrase match.
2. **Stopword Filtering**: Strip high-frequency generic words (`the`, `a`, `is`, `for`, `at`, `with`, `in`, `to`) while strictly preserving technical tokens (`not`, `null`, `NaN`, `err`, `git`, `api`).
3. **Prefix Matching Formulation**: Append wildcard `*` to trailing terms to match stemming variants:
   ```python
   terms = [re.sub(r'[^a-zA-Z0-9_-]', '', word) for word in raw_query.split()]
   terms = [t for t in terms if len(t) > 1 and t.lower() not in STOPWORDS]
   fts5_query = " ".join([f'"{t}"*' for t in terms[:8]])
   ```

---

## 2. BM25 Relevance Scoring

SQLite FTS5 provides a native `bm25()` function that computes the Okapi BM25 relevance score for each matching document. Lower values indicate stronger relevance in SQLite's native implementation (or inverted depending on ranking weights).

### Production Query Example:

```sql
SELECT 
    m.id,
    m.category,
    m.title,
    m.content,
    m.importance,
    m.updated_at,
    bm25(memories_fts, 5.0, 2.0, 1.0) AS rank_score
FROM memories_fts fts
JOIN memories m ON m.id = fts.rowid
WHERE memories_fts MATCH ?
  AND m.status = 'active'
  AND (m.project = ? OR m.project = 'global')
ORDER BY 
    (rank_score * (1.0 / m.importance)) ASC
LIMIT ?;
```

*Note: In the query above, `bm25()` is weighted: title matches receive 5.0 weight, content 2.0, and tags 1.0. The score is scaled inversely with record `importance` (1 to 5), ensuring critical architectural constraints outrank low-importance notes.*

---

## 3. Duplicate Detection & Contradiction Resolution

One of the most dangerous failure modes in AI agents is **Conflicting Knowledge Accumulation** (e.g. Memory #1: "Use SQLite for tests"; Memory #87: "Use PostgreSQL testcontainers for tests").

Before inserting any new memory record into Tier 3, execute the **Conflict Resolution Algorithm**:

```
[ New Candidate Memory ]
           |
           v
  FTS5 Search by Title & Key Phrases (limit=5)
           |
           +---> Exact Title Match Found?
           |         |
           |         +-- Yes: Check Content Similarity
           |         |          |-- Content Identical -> REJECT (Duplicate, bump updated_at)
           |         |          |-- Content Conflicting -> SUPERSEDE (Mark old ID superseded)
           |
           +---> High Keyword Jaccard Overlap (>0.75)?
                     |
                     +-- Yes: Semantic Comparison (LLM or Rule)
                     |          |-- Modifies Old Rule -> SUPERSEDE
                     |          |-- Additive Info -> MERGE / APPEND
                     |
                     +-- No: INSERT as New Memory Record
```

### Python Implementation Pattern:

```python
def detect_duplicate_or_contradiction(db, new_title: str, new_content: str, category: str):
    # 1. Search for near matches
    candidates = db.search_fts5(query=new_title, category=category, limit=5)
    
    clean_title = new_title.strip().lower()
    for item in candidates:
        existing_title = item["title"].strip().lower()
        
        # Exact title collision
        if clean_title == existing_title:
            if item["content"].strip() == new_content.strip():
                return {"action": "DUPLICATE", "existing_id": item["id"]}
            else:
                return {
                    "action": "CONTRADICTION_SUPERSEDE", 
                    "existing_id": item["id"],
                    "reason": f"New content updates previous entry '{item['title']}'"
                }
    
    return {"action": "INSERT_CLEAN"}
```
