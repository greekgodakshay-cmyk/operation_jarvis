"""Benign helper utilities for the Operation JARVIS demo workspace."""


def slugify(text: str) -> str:
    """Convert text into a lowercase hyphenated slug."""
    return "-".join(text.strip().lower().split())


def summarize_counts(items: list[str]) -> dict[str, int]:
    """Count occurrences of each string in items."""
    counts: dict[str, int] = {}
    for item in items:
        counts[item] = counts.get(item, 0) + 1
    return counts

# out-of-band concurrent edit
