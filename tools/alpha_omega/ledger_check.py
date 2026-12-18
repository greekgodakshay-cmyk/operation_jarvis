"""Validate canonical Alpha Omega requirement ledger and compute completion gates."""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

VALID_STATUSES = frozenset({
    "NOT_STARTED",
    "INHERITED_EVIDENCE",
    "PARTIAL",
    "IMPLEMENTED_UNVERIFIED",
    "VERIFIED",
    "HUMAN_GATED",
    "BLOCKED",
    "UNSUPPORTED",
})

EXPECTED_IDS = [f"R{i:02d}" for i in range(1, 63)]
ROW_RE = re.compile(r"^\|\s*(R\d{2})\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|")


def parse_ledger(path: Path) -> Tuple[Dict[str, Dict[str, str]], List[str]]:
    errors: List[str] = []
    rows: Dict[str, Dict[str, str]] = {}
    if not path.is_file():
        return rows, [f"Ledger file missing: {path}"]

    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        m = ROW_RE.match(line.strip())
        if not m:
            continue
        req_id, title, status, evidence, next_action = (g.strip() for g in m.groups())
        if req_id in rows:
            errors.append(f"Line {lineno}: duplicate requirement ID {req_id}")
            continue
        if status not in VALID_STATUSES:
            errors.append(f"Line {lineno}: invalid status {status!r} for {req_id}")
        if status == "VERIFIED" and (not evidence or evidence.lower() in {"none", "n/a", "-", "tbd"}):
            errors.append(f"Line {lineno}: VERIFIED requirement {req_id} missing evidence reference")
        rows[req_id] = {
            "title": title,
            "status": status,
            "evidence": evidence,
            "next_action": next_action,
        }

    missing = [rid for rid in EXPECTED_IDS if rid not in rows]
    extra = [rid for rid in rows if rid not in EXPECTED_IDS]
    if missing:
        errors.append(f"Missing requirement IDs: {missing}")
    if extra:
        errors.append(f"Unexpected requirement IDs: {extra}")
    if not rows:
        errors.append("Empty requirement ledger")
    return rows, errors


def summarize(rows: Dict[str, Dict[str, str]]) -> Dict[str, int]:
    counts: Dict[str, int] = {s: 0 for s in VALID_STATUSES}
    for row in rows.values():
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return counts


def main() -> int:
    repo = Path(__file__).resolve().parents[2]
    ledger_path = Path(sys.argv[1]) if len(sys.argv) > 1 else repo / "docs" / "alpha_omega" / "LEDGER.md"
    rows, errors = parse_ledger(ledger_path)
    counts = summarize(rows)
    total = len(rows)
    verified = counts["VERIFIED"]
    engineering_gate = (len(errors) == 0) and (total == 62) and (verified == 62)
    session_closure_gate = (len(errors) == 0) and (total == 62)

    print(f"Ledger: {ledger_path}")
    print(f"Total parsed: {total}/62 | Verified: {verified}/62")
    for status in sorted(VALID_STATUSES):
        if counts[status]:
            print(f"  {status}: {counts[status]}")
    if errors:
        print("ERRORS:")
        for err in errors:
            print(f"  - {err}")
    print(f"Engineering Completion Gate: {'PASS' if engineering_gate else 'FAIL'}")
    print(f"Session Closure Gate: {'PASS' if session_closure_gate else 'FAIL'}")
    return 0 if session_closure_gate else 1


if __name__ == "__main__":
    raise SystemExit(main())
