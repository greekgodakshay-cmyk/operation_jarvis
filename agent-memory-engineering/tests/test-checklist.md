# Quality Assurance & Verification Checklist

Use this 10-point checklist before distributing, packaging, or installing the **Agent Memory Engineering** skill package.

---

## 1. Environment & Database Prerequisites
- [ ] SQLite version is 3.35.0 or newer (`SELECT sqlite_version();`).
- [ ] SQLite FTS5 extension is enabled (`SELECT * FROM pragma_compile_options WHERE compile_options LIKE '%FTS5%';`).
- [ ] Database file permissions allow read/write for the active agent process only.

## 2. Schema & Storage Integrity
- [ ] Master `memories` table exists with primary key, UUID, category, title, content, and status columns.
- [ ] Virtual table `memories_fts` is bound correctly via insert/update/delete triggers.
- [ ] Records can be inserted and queried immediately with BM25 ranking.

## 3. Retrieval & Deduplication
- [ ] Search query formulation sanitizes invalid FTS5 punctuation without raising SQL syntax errors.
- [ ] Exact title collision correctly triggers `CONTRADICTION_SUPERSEDE` or `DUPLICATE` action.
- [ ] Superseded records are strictly excluded from runtime context injection (`status = 'active'`).

## 4. Context Injection & Token Budgets
- [ ] Injected memory blocks conform to the maximum token ceiling (e.g. 2,000 tokens).
- [ ] Category budgets prevent monopolization by any single category.
- [ ] Truncation logic gracefully handles long texts without cutting off mid-tag.

## 5. Security & Privacy Hardening
- [ ] Automated regex secret redactor strips API keys, bearer tokens, and private key headers.
- [ ] Database file is confined within authorized workspace directories (path jail validation passes).
- [ ] Cross-project queries isolate project-scoped memories while sharing `global` records.

## 6. Manifest & Marketplace Compliance
- [ ] `manifest.json` matches Agensi.io skill specification and passes JSON schema validation.
- [ ] `plugin.json` is present for Claude Code and IDE plugin discovery.
- [ ] No hardcoded private hostnames, local user directories, or proprietary credentials exist in any file.
