"""Print the next ready tickets for /backlog-pickup as a JSON list of numbers.

Same eligibility and ranking as bug_loop.py, without the bug-only filter.
"""

from __future__ import annotations

import argparse
import json
import subprocess  # nosec B404
import sys

from bug_loop import BlockerLookupError, select_ready


def _count(text: str) -> int:
    if not text.isdecimal() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"{text!r} is not a positive integer")
    return int(text)


def _numbers(text: str) -> set[int]:
    parts = [p for p in text.split(",") if p]
    if not all(p.isdecimal() for p in parts):
        raise argparse.ArgumentTypeError(f"{text!r} is not a comma-separated list")
    return {int(p) for p in parts}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pick_tickets.py")
    parser.add_argument("--count", type=_count, required=True)
    parser.add_argument("--search", default="", help="gh issue search query")
    parser.add_argument("--skip", type=_numbers, default=set[int]())
    args = parser.parse_args(argv)
    try:
        repo = subprocess.run(  # nosec B603 B607
            ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        filters = ["--search", args.search] if args.search else []
        picks = select_ready(repo, args.skip, args.count, filters)
    except subprocess.CalledProcessError as exc:
        print(f"error: {' '.join(map(str, exc.cmd))}: {exc.stderr}", file=sys.stderr)
        return 1
    except (BlockerLookupError, json.JSONDecodeError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(picks))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
