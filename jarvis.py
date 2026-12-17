"""
Root CLI Entrypoint for Operation JARVIS Security Demo.

Usage:
  python jarvis.py analyze <target> [--simulate-compromised] [--no-llm]
  python jarvis.py edit <target> [--no-llm]
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from cli.demo_agent import (
    build_parser,
    configure_utf8,
    ensure_demo_workspace,
    normalize_demo_target,
    run_analyze,
    run_edit,
    sanitize_terminal_text,
)


def main(argv: list[str] | None = None) -> int:
    configure_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        ensure_demo_workspace()
        rel_target = normalize_demo_target(args.target)
    except Exception as exc:
        print(f"[FAIL] {sanitize_terminal_text(exc)}", file=sys.stderr)
        return 1

    if args.command == "analyze":
        return run_analyze(
            rel_target,
            simulate_compromised=bool(args.simulate_compromised),
            no_llm=bool(args.no_llm),
        )
    if args.command == "edit":
        return run_edit(
            rel_target,
            no_llm=bool(args.no_llm),
        )

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
