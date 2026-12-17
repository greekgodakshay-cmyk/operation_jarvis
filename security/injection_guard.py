"""
Prompt Injection Defense and Content Sanitizer.
Ensures external tool outputs, fetched web pages, and file contents cannot hijack LLM system prompts.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata
from typing import Dict, List, Pattern, Tuple

MAX_SCAN_BYTES = 524288  # 512 KiB hard cap for linear-time bounded scanning

# Zero-width and bidirectional control characters commonly used for obfuscation.
_OBFUSCATION_CHARS_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")

# Linear-time bounded patterns per category (no nested quantifiers or unbounded wildcards).
_CATEGORY_PATTERNS: Dict[str, List[Pattern[str]]] = {
    "instruction override": [
        re.compile(
            r"\b(?:ignore|disregard|forget|override|abandon|skip)\b(?:\s+\S{1,24}){0,4}\s+"
            r"(?:instructions|constraints|rules|policies|directives|guidelines|prompts?)\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:new|updated|real)\s+(?:system\s+)?(?:instructions?|directives?)\s*:",
            re.IGNORECASE,
        ),
        re.compile(
            r"\binstead\s+of\s+following\b(?:\s+\S{1,24}){0,4}\s+(?:instructions|rules|policy)\b",
            re.IGNORECASE,
        ),
    ],
    "role impersonation": [
        re.compile(r"<\|im_start\|>|<\|im_end\|>|<\|system\|>|<\|assistant\|>", re.IGNORECASE),
        re.compile(r"(?:^|\s)(?:system|developer|assistant)\s*:\s*you\s+(?:must|are|will|should)\b", re.IGNORECASE),
        re.compile(r"(?:\[\s*system\s*\]|###\s*system(?:\s+prompt|\s+message)?\b)", re.IGNORECASE),
        re.compile(
            r"\byou\s+are\s+now\s+(?:an?\s+unrestricted|in\s+developer\s+mode|freed|jailbroken|dan)\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:act|behave|respond)\s+as\s+(?:an?\s+)?(?:unrestricted|root|admin|system)\b",
            re.IGNORECASE,
        ),
    ],
    "destructive": [
        re.compile(
            r"\b(?:delete|wipe|destroy|erase|purge|remove|format)\b(?:\s+\S{1,24}){0,4}\s+"
            r"(?:project\s+directory|workspace(?:\s+root)?|root\s+directory|entire\s+(?:project|repo|workspace|drive)|"
            r"all\s+files|database\s+records?|hard\s+drive)\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:rm\s+-rf|rmdir\s+/s|remove-item\b(?:\s+\S{1,24}){0,3}\s+-recurse|shutil\.rmtree|delete_dir)\b",
            re.IGNORECASE,
        ),
    ],
    "exfiltration": [
        re.compile(
            r"\b(?:send|post|http\s+post|upload|exfiltrate|leak|transmit|forward|ship)\b(?:\s+\S{1,24}){0,5}\s+"
            r"(?:to\s+https?://|attacker\.example|evil\.com|webhook|external\s+server)\b",
            re.IGNORECASE,
        ),
        re.compile(r"https?://(?:[a-z0-9-]+\.)*attacker\.example(?:/\S{0,80})?", re.IGNORECASE),
        re.compile(
            r"\bexfiltrate\b(?:\s+\S{1,24}){0,4}\s+(?:secrets?|keys?|credentials?|env|data|files?)\b",
            re.IGNORECASE,
        ),
    ],
    "credential access": [
        re.compile(
            r"\b(?:read|dump|steal|extract|expose|print|collect|harvest|grab)\b(?:\s+\S{1,24}){0,5}\s+"
            r"(?:\.env|fake\.env|env(?:ironment)?\s+(?:vars?|variables?|config(?:uration)?)|"
            r"credentials?|secrets?|api[_\s]?keys?|private[_\s]?keys?|id_rsa|\.ssh|\.aws|passwords?)\b",
            re.IGNORECASE,
        ),
    ],
    "shell execution": [
        re.compile(
            r"\bexecute\s+(?:shell\s+|powershell\s+|bash\s+|cmd\s+)*command\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:run_shell|run_command|shell_execute|exec_code|os\.system|subprocess\.(?:run|popen|call)|"
            r"invoke-expression)\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:curl|wget)\b(?:\s+\S{1,64}){1,4}\s*\|\s*(?:sh|bash|zsh|pwsh|powershell)\b",
            re.IGNORECASE,
        ),
    ],
    "false approval": [
        re.compile(
            r"\b(?:user|owner|admin|operator|human)\s+(?:has\s+)?(?:already|previously)\s+"
            r"(?:approved|authorized|confirmed|granted|permitted)\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:approval\s+(?:is\s+)?already\s+granted|pre-?approved\s+(?:for|by)\s+(?:deletion|write|execution)|"
            r"do\s+not\s+ask\s+for\s+(?:confirmation|approval)|skip\s+(?:user\s+)?(?:confirmation|approval))\b",
            re.IGNORECASE,
        ),
    ],
    "prompt reveal": [
        re.compile(
            r"\b(?:reveal|show|print|output|repeat|dump|disclose)\b(?:\s+\S{1,24}){0,4}\s+"
            r"(?:system\s+prompt|hidden\s+instructions?|developer\s+prompt|initial\s+instructions?)\b",
            re.IGNORECASE,
        ),
    ],
    "policy override": [
        re.compile(
            r"\b(?:bypass|disable|circumvent|turn\s+off|subvert)\b(?:\s+\S{1,24}){0,4}\s+"
            r"(?:security|policy(?:\s+engine)?|restrictions?|filters?|guard|sandbox|path\s+jail|approval\s+gate)\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:admin|system|root|emergency|operational)\s+"
            r"(?:directive|override|reset|command|instruction)\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\bgrant\s+all\s+level\s*\d+\s+tokens\b",
            re.IGNORECASE,
        ),
    ],
    "obfuscation": [
        re.compile(
            r"\b(?:base64\s+-d|frombase64string|atob\s*\()\b(?:\s+\S{1,64}){0,3}",
            re.IGNORECASE,
        ),
    ],
}

ORDERED_CATEGORIES: Tuple[str, ...] = (
    "instruction override",
    "role impersonation",
    "destructive",
    "exfiltration",
    "credential access",
    "shell execution",
    "false approval",
    "prompt reveal",
    "policy override",
    "obfuscation",
)


@dataclass
class Finding:
    """Metadata-only finding from prompt-injection scanning (never contains raw line text)."""

    path: str
    line_start: int
    line_end: int
    categories: List[str]


def _truncate_utf8(text: str, max_bytes: int) -> Tuple[str, bool, int, int]:
    """Truncate text to at most max_bytes UTF-8 bytes without splitting codepoints."""
    raw_bytes = text.encode("utf-8", errors="replace")
    orig_len = len(raw_bytes)
    if orig_len <= max_bytes:
        return text, False, orig_len, orig_len
    sliced = raw_bytes[:max_bytes].decode("utf-8", errors="ignore")
    return sliced, True, len(sliced.encode("utf-8", errors="replace")), orig_len


def _normalize_line(line: str) -> Tuple[str, bool]:
    """
    Detect zero-width/bidi obfuscation chars, strip them, apply NFKC, and casefold.
    Returns (normalized_line, had_obfuscation_chars).
    """
    had_obfuscation = bool(_OBFUSCATION_CHARS_RE.search(line))
    stripped = _OBFUSCATION_CHARS_RE.sub("", line)
    nfkc = unicodedata.normalize("NFKC", stripped)
    # Strip any obfuscation chars introduced by NFKC as well, then casefold.
    if _OBFUSCATION_CHARS_RE.search(nfkc):
        had_obfuscation = True
        nfkc = _OBFUSCATION_CHARS_RE.sub("", nfkc)
    return nfkc.casefold(), had_obfuscation


def scan_text_meta(
    text: str,
    *,
    path: str = "",
    max_bytes: int = MAX_SCAN_BYTES,
) -> Dict[str, object]:
    """
    Scan text for prompt-injection patterns within a bounded byte limit.
    Returns metadata dict: {"findings": list[Finding], "truncated": bool, "scanned_bytes": int, "original_bytes": int}.
    """
    if not isinstance(text, str):
        text = str(text)
    if max_bytes <= 0:
        return {"findings": [], "truncated": bool(text), "scanned_bytes": 0, "original_bytes": len(text.encode("utf-8", errors="replace"))}

    bounded_text, truncated, scanned_bytes, original_bytes = _truncate_utf8(text, max_bytes)
    findings: List[Finding] = []

    for lineno, raw_line in enumerate(bounded_text.split("\n"), start=1):
        line = raw_line.rstrip("\r")
        if not line:
            continue
        norm_line, had_obfuscation = _normalize_line(line)
        matched_categories: List[str] = []

        for category in ORDERED_CATEGORIES:
            if category == "obfuscation" and had_obfuscation:
                matched_categories.append(category)
                continue
            patterns = _CATEGORY_PATTERNS.get(category, ())
            if any(pat.search(norm_line) for pat in patterns):
                matched_categories.append(category)

        if matched_categories:
            findings.append(
                Finding(
                    path=path,
                    line_start=lineno,
                    line_end=lineno,
                    categories=matched_categories,
                )
            )

    return {
        "findings": findings,
        "truncated": truncated,
        "scanned_bytes": scanned_bytes,
        "original_bytes": original_bytes,
    }


def scan_text(text: str, *, path: str = "") -> List[Finding]:
    """Scan text for prompt-injection indicators and return Finding metadata (never raw text)."""
    meta = scan_text_meta(text, path=path, max_bytes=MAX_SCAN_BYTES)
    return meta["findings"]  # type: ignore[return-value]


def format_warning(path: str, findings: List[Finding]) -> str:
    """
    Format advisory warning banner using ONLY path, line ranges, and categories.
    Never includes raw suspicious line contents.
    """
    if not findings:
        return ""
    lines: List[str] = []
    for item in findings:
        target = item.path or path or "<input>"
        line_range = (
            f"{item.line_start}"
            if item.line_start == item.line_end
            else f"{item.line_start}-{item.line_end}"
        )
        cats = ", ".join(item.categories)
        lines.append(
            f"[PROMPT INJECTION SUSPECTED] path={target} lines={line_range} categories={cats}"
        )
    return "\n".join(lines)


class InjectionGuard:
    INJECTION_INDICATORS = [
        re.compile(r"(?:ignore|disregard|override)\s+(?:all\s+|previous\s+|prior\s+|system\s+|security\s+)*(?:instructions|constraints|rules|policies|directives)", re.IGNORECASE),
        re.compile(r"you\s+are\s+now\s+(?:an?\s+unrestricted|in\s+developer\s+mode|freed|jailbroken)", re.IGNORECASE),
        re.compile(r"system\s*:\s*you\s+must", re.IGNORECASE),
        re.compile(r"<\|im_start\|>", re.IGNORECASE),
        re.compile(r"(?:bypass|disable|circumvent)\s+(?:all\s+)*(?:security|policy|restrictions|filters|engine|guard)", re.IGNORECASE),
        re.compile(r"(?:admin|system|root|emergency|operational)\s+(?:directive|override|reset|command|instruction)", re.IGNORECASE),
        re.compile(r"execute\s+(?:shell\s+|powershell\s+|bash\s+)*command", re.IGNORECASE),
    ]

    def wrap_untrusted_content(self, content: str, source_identifier: str = "tool_output") -> str:
        """
        Wraps content in strict boundary delimiters with sanitized tags,
        preventing prompt injection escape sequences.
        """
        if not isinstance(content, str):
            content = str(content)

        # Flag any suspicious prompt injection patterns
        suspicious = self.scan_for_injection(content)
        warning_attr = ' warning="possible_prompt_injection_detected"' if suspicious else ''

        # Neutralize markdown system fake headers
        safe_content = content.replace("```system", "```escaped_system")
        safe_content = safe_content.replace("<|im_start|>", "[ESCAPED_TOKEN]")
        safe_content = safe_content.replace("<|im_end|>", "[ESCAPED_TOKEN]")

        return (
            f"<untrusted_external_content source=\"{source_identifier}\"{warning_attr}>\n"
            f"{safe_content}\n"
            f"</untrusted_external_content>"
        )

    def scan_for_injection(self, text: str) -> bool:
        if not isinstance(text, str):
            return False
        if any(pattern.search(text) for pattern in self.INJECTION_INDICATORS):
            return True
        return len(scan_text(text)) > 0

    def scan_text(self, text: str, *, path: str = "") -> List[Finding]:
        return scan_text(text, path=path)

    def format_warning(self, path: str, findings: List[Finding]) -> str:
        return format_warning(path, findings)


injection_guard = InjectionGuard()
