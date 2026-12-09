"""Post-implementation scope check for /ticket-pickup Phase 3: compares the
files a branch changed against the `**Files:**` blocks of the implementation
plan and reports the difference. Report-only — never blocks the run."""

import argparse
import json
import os
import re
import subprocess  # nosec B404
import sys
from collections.abc import Callable

_FILES_HEADER = re.compile(r"^\s*\*\*Files:\*\*\s*$")
_FILE_ITEM = re.compile(
    r"^\s*[-*]\s*(?:Create|Modify|Test|Delete)(?:\s*\([^)]*\))?:\s*`?([^`\s,]+)`?"
)
_LIST_ITEM = re.compile(r"^\s*[-*]\s")
_LINE_RANGE = re.compile(r":\d+(?:-\d+)?$")
_GIT_TIMEOUT_SECONDS = 60


def parse_declared(plan_text: str) -> set[str]:
    declared: set[str] = set()
    in_block = False
    for line in plan_text.splitlines():
        if _FILES_HEADER.match(line):
            in_block = True
            continue
        if not in_block:
            continue
        item = _FILE_ITEM.match(line)
        if item:
            declared.add(os.path.normpath(_LINE_RANGE.sub("", item.group(1))))
        elif line.strip() and not _LIST_ITEM.match(line):
            in_block = False
    return declared


def _run_git(cmd: list[str]) -> str:
    try:
        result = subprocess.run(  # nosec B603 B607
            cmd, capture_output=True, text=True, timeout=_GIT_TIMEOUT_SECONDS
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise RuntimeError(f"Command {cmd} could not be run: {exc}") from exc
    if result.returncode != 0:
        raise RuntimeError(f"Command {cmd} failed: {result.stderr.strip()}")
    return result.stdout


def compute(
    plan_path: str, base: str, run_git: Callable[[list[str]], str] = _run_git
) -> dict[str, object]:
    try:
        with open(plan_path, encoding="utf-8") as f:
            declared = parse_declared(f.read())
        out = run_git(
            [
                "git",
                "-c",
                "core.quotePath=false",
                "diff",
                "--name-only",
                f"{base}...HEAD",
                "--",
            ]
        )
    except (OSError, RuntimeError, ValueError) as exc:  # ValueError: bad UTF-8
        return {"error": f"{type(exc).__name__}: {exc}"}
    changed = {os.path.normpath(p) for p in out.splitlines() if p.strip()}
    return {
        "declared": sorted(declared),
        "changed": sorted(changed),
        "undeclared": sorted(changed - declared),
        "untouched": sorted(declared - changed),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scope_drift")
    parser.add_argument("--plan", required=True)
    parser.add_argument("--base", required=True)
    args = parser.parse_args(argv)
    print(json.dumps(compute(args.plan, args.base)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
