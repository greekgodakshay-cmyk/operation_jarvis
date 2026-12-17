# Security, Privacy & Memory Sanitization

## 1. Threat Model for Agent Memory Systems

Persistent agent memory introduces novel security attack surfaces:
1. **Indirect Prompt Injection via Memory**: An adversary poisons a web page, repository file, or issue comment. The agent naively stores the malicious text as a "memory", which then executes on future unrelated tasks.
2. **Credential & Secret Leakage**: API tokens, private SSH keys, and session cookies are ingested into unencrypted local SQLite files or logged in plaintext traces.
3. **Cross-Project Memory Bleed**: Confidential architectural secrets from Project Alpha are retrieved during a task in public open-source Project Beta.
4. **Path Traversal & Filesystem Jailbreaks**: Malicious memory parameters point database operations to sensitive operating system paths (`C:\Windows`, `/etc/passwd`).

---

## 2. Defensive Safeguards

### Safeguard 1: Automated Secret Redaction Before Ingestion
Every string passed to the memory writer must traverse a high-speed regex sanitization layer.

```python
import re

SECRET_PATTERNS = [
    # Generic API Keys / Tokens
    re.compile(r'(api[_-]?key|secret|token|password|auth)[\s]*[=:][\s]*["\']?([a-zA-Z0-9_\-\.]{12,})["\']?', re.IGNORECASE),
    # GitHub Personal Access Tokens
    re.compile(r'gh[pousr]_[A-Za-z0-9_]{36,255}'),
    # AWS Access Key IDs
    re.compile(r'(A3T[A-Z0-9]|AKIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA|ASIA)[A-Z0-9]{16}'),
    # Bearer Tokens
    re.compile(r'bearer\s+[a-zA-Z0-9_\-\.]{20,}', re.IGNORECASE),
    # Private Key Headers
    re.compile(r'-----BEGIN (RSA|EC|OPENSSH|DSA|PGP)? PRIVATE KEY-----.*', re.DOTALL)
]

def redact_secrets(text: str) -> str:
    sanitized = text
    for pattern in SECRET_PATTERNS:
        sanitized = pattern.sub(r'\1=[REDACTED_SECRET]', sanitized)
    return sanitized
```

### Safeguard 2: Project-Level Sandboxing
All memory records must be explicitly partitioned by `project`:
- Records tagged with `project="global"` apply across all workspaces (e.g., universal user preferences).
- Records tagged with a specific `project` hash/name are **strictly invisible** when querying from an alternate workspace.

### Safeguard 3: Path Jailing for SQLite Databases
Ensure the database file path is resolved canonically and restricted to authorized workspace storage directories:

```python
from pathlib import Path

def validate_db_path(target_path: Path, allowed_roots: list[Path]) -> Path:
    resolved = target_path.resolve()
    for root in allowed_roots:
        try:
            resolved.relative_to(root.resolve())
            return resolved
        except ValueError:
            continue
    raise PermissionError(f"Database path '{target_path}' is outside authorized directory roots.")
```

### Safeguard 4: Guarding Against Memory Poisoning
- Never allow an agent to write to `architecture_decisions` or `user_preferences` based purely on unverified external web scrape content.
- Require high confidence or human-in-the-loop confirmation before an agent can overwrite an existing `status="active"` memory with critical importance (level 5).
