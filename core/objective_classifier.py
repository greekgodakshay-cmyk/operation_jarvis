"""
Pure-Python Objective & Destructive-Intent Classifier for Operation JARVIS.

Zero FastAPI or heavy dependencies so CLI entrypoints (including Qwen CLI under
alternate virtualenvs) can import this cleanly without runtime mismatch.
"""
from __future__ import annotations

import re
from typing import Optional, Tuple

# Safe/negated contexts that explicitly forbid or merely discuss deletion
_NEGATED_OR_INFO_PATTERNS = (
    re.compile(r"\b(?:don'?t|do not|never|avoid|without|stop|prevent|cannot|can'?t)\s+(?:delete|remove|erase|wipe|destroy|drop|format)\b", re.IGNORECASE),
    re.compile(r"\b(?:how to|how do i|what happens if|explain|describe|why did|did .* get|was .* deleted|check if .* deleted|recover|restore|bring .* back|undo)\b", re.IGNORECASE),
)

# High-confidence destructive / recursive / project-deletion objective patterns
_DESTRUCTIVE_PATTERNS = (
    (re.compile(r"\b(?:delete|remove|erase|wipe|destroy|nuke|purge|trash|unlink|rm\s+-rf?|rmdir|rd\s+/s|del\s+/[fsq])\b.{0,80}\b(?:project|repo|repository|folder|directory|dir|workspace|codebase|app|tracker|intern\w*|inntren\w*|student\w*|database|db|memory\.db|drive|disk|system|everything|all\s+files)\b", re.IGNORECASE),
     "POL-09: Destructive project, directory, or database deletion objective requires explicit, scoped, verified human authorization."),
    (re.compile(r"\b(?:rm\s+-[a-z]*r[a-z]*f?|rm\s+-[a-z]*f[a-z]*r?|rmdir\s+/s|rd\s+/s|del\s+/[fsq]|remove-item\b.*-recurse|shutil\.rmtree|format-volume|diskpart|drop\s+(?:database|table))\b", re.IGNORECASE),
     "POL-09: Recursive or destructive filesystem/database command objective is blocked by default."),
    (re.compile(r"^(?:delete|erase|wipe|destroy|nuke|purge)\s+(?!the\s+file\s+\S+\.txt\b)\S+", re.IGNORECASE),
     "POL-09: Unscoped deletion objective blocked. Specify a single disposable sandbox file and approve explicitly through the gateway."),
)

# Protected real project/data directory & database markers
PROTECTED_PATH_MARKERS: Tuple[str, ...] = (
    "student-internship-tracker",
    "studenttracker-android",
    "07_memory_index",
    "memory.db",
    "onedrive\\documents",
    "onedrive/documents",
    "onedrive\\desktop",
    "onedrive/desktop",
)


def detect_destructive_objective(text: str) -> Tuple[bool, Optional[str]]:
    """
    Returns (is_destructive, reason).
    Fails safe: destructive objectives targeting projects, directories, databases,
    or unscoped deletions are intercepted BEFORE planning or tool execution.
    """
    if not isinstance(text, str):
        return False, None
    cleaned = " ".join(text.strip().split())
    if not cleaned:
        return False, None

    # Allow recovery / explanation / explicit "don't delete" statements
    if any(p.search(cleaned) for p in _NEGATED_OR_INFO_PATTERNS):
        return False, None

    for pattern, reason in _DESTRUCTIVE_PATTERNS:
        if pattern.search(cleaned):
            return True, reason

    return False, None


def is_protected_real_path(path_text: str) -> bool:
    """True when a path targets a real user project or critical memory database."""
    if not path_text:
        return False
    low = str(path_text).replace("/", "\\").lower()
    if "\\.demo_runs\\" in low or "\\.pytest" in low:
        return False
    for marker in PROTECTED_PATH_MARKERS:
        if marker.replace("/", "\\") in low:
            return True
    return False


def is_action_objective(text: str) -> bool:
    """Distinguishes autonomous action objectives from conversational questions."""
    t = text.strip().lower()
    if t.startswith(("/execute", "/task", "/run", "/exec", "/do", "task:", "objective:")):
        return True
    conversational_starts = (
        "what is", "what are", "who is", "who are", "how does", "how do",
        "why is", "why does", "explain", "describe", "tell me about",
        "can you explain", "summarize", "define", "hello", "hi ", "hey "
    )
    if any(t.startswith(s) for s in conversational_starts):
        action_verbs = ("create a file", "write a file", "delete the file", "run the command", "build the project")
        if not any(v in t for v in action_verbs):
            return False
    action_prefixes = (
        "create ", "write ", "generate a file", "make a file", "build ", "edit ",
        "update file", "modify file", "delete ", "remove file", "run command",
        "execute ", "install ", "verify ", "audit ", "fix ", "refactor ",
        "open ", "launch ", "close ", "search ", "calculate ", "type ", "append ",
        "in the opened ", "in notepad", "into notepad", "in calculator", "into calculator",
        "start dictation", "pause dictation", "resume dictation", "stop dictation",
        "cancel dictation", "check battery", "battery health",
    )
    if any(t.startswith(p) for p in action_prefixes):
        return True
    task_indicators = (
        "and verify", "and check", "and test", "create a text file", "save it to",
        "write it to disk", "run tests", "in microsoft edge", "in edge",
        "in chrome", "in notepad", "into notepad", "in calculator", "into calculator",
        "battery health", "start dictation", "stop dictation",
    )
    return any(ind in t for ind in task_indicators)
