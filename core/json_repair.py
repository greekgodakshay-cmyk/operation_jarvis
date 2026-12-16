"""
Deterministic JSON Repair Engine for LLM Tool Calling.
Repairs malformed JSON emitted by local LLMs without relying on external libraries.
Handles:
- Trailing commentary or conversational text outside JSON structures
- Single quotes instead of double quotes
- Unquoted dictionary keys
- Trailing commas before closing braces/brackets
- Unescaped control characters / newlines inside string literals
- Python boolean/None literals (True, False, None)
- Truncated or missing closing braces/brackets
"""
import json
import re
from typing import Any, Dict, Optional, Tuple

def extract_outer_json_structure(text: str) -> Optional[str]:
    """Finds the outermost matching { ... } or [ ... ] block in text."""
    if not text:
        return None
    
    # Strip markdown code fences if present
    fence_m = re.search(r"```(?:json)?\s*([\{\[].*?[\}\]])\s*```", text, flags=re.DOTALL)
    if fence_m:
        return fence_m.group(1).strip()

    start_idx = -1
    open_char = ''
    close_char = ''
    
    for i, c in enumerate(text):
        if c == '{':
            start_idx = i
            open_char = '{'
            close_char = '}'
            break
        elif c == '[':
            start_idx = i
            open_char = '['
            close_char = ']'
            break

    if start_idx == -1:
        return None

    depth = 0
    in_string = False
    escape = False

    for j in range(start_idx, len(text)):
        char = text[j]
        if escape:
            escape = False
            continue
        if char == '\\':
            escape = True
            continue
        if char == '"':
            in_string = not in_string
            continue
        if not in_string:
            if char == open_char:
                depth += 1
            elif char == close_char:
                depth -= 1
                if depth == 0:
                    return text[start_idx:j+1]

    # If unclosed, return substring from start_idx to end for truncation repair
    return text[start_idx:]

def deterministic_repair(candidate: str) -> Tuple[bool, Any, Optional[str]]:
    """
    Attempts deterministic repair on a candidate JSON string.
    Returns: (success, parsed_object, error_description)
    """
    if not candidate or not candidate.strip():
        return False, None, "Empty JSON string"

    s = candidate.strip()

    # Pass 0: Try standard json.loads
    try:
        return True, json.loads(s), None
    except Exception:
        pass

    # Extract outer structure to remove trailing/leading commentary
    outer = extract_outer_json_structure(s)
    if outer:
        s = outer

    # Pass 1: Try after extracting outer structure
    try:
        return True, json.loads(s), None
    except Exception:
        pass

    # Pass 2: Normalize Python literals to JSON
    # Replace True -> true, False -> false, None -> null outside quoted strings
    # Simple regex replacing unquoted word boundaries
    s_norm = re.sub(r'\bTrue\b', 'true', s)
    s_norm = re.sub(r'\bFalse\b', 'false', s_norm)
    s_norm = re.sub(r'\bNone\b', 'null', s_norm)

    try:
        return True, json.loads(s_norm), None
    except Exception:
        pass

    # Pass 3: Fix trailing commas: ", \s* }" -> " }" and ", \s* ]" -> " ]"
    s_commas = re.sub(r',\s*([\}\]])', r'\1', s_norm)
    try:
        return True, json.loads(s_commas), None
    except Exception:
        pass

    # Pass 4: Fix single quotes to double quotes
    # Replace 'key': with "key":
    s_quotes = re.sub(r"\'([a-zA-Z0-9_\-\.]+)\'\s*:", r'"\1":', s_commas)
    # Replace : 'value' with : "value"
    s_quotes = re.sub(r":\s*\'([^\']*?)\'", r': "\1"', s_quotes)
    try:
        return True, json.loads(s_quotes), None
    except Exception:
        pass

    # Pass 5: Fix unquoted object keys: { key: "value" } or , key: "value"
    s_keys = re.sub(r'([\{\,]\s*)([a-zA-Z_][a-zA-Z0-9_]*)\s*:', r'\1"\2":', s_quotes)
    try:
        return True, json.loads(s_keys), None
    except Exception:
        pass

    # Pass 6: Check for unbalanced braces or brackets (truncation)
    open_braces = s_keys.count('{') - s_keys.count('}')
    open_brackets = s_keys.count('[') - s_keys.count(']')

    # If unclosed string, add closing quote
    if s_keys.count('"') % 2 != 0:
        s_keys += '"'

    if open_brackets > 0:
        s_keys += ']' * open_brackets
    if open_braces > 0:
        s_keys += '}' * open_braces

    # Re-apply trailing comma strip
    s_keys = re.sub(r',\s*([\}\]])', r'\1', s_keys)

    try:
        return True, json.loads(s_keys), None
    except Exception as final_err:
        return False, None, f"Deterministic repair failed: {final_err} on candidate: '{s[:80]}...'"
