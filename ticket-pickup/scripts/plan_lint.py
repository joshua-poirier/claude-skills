"""Deterministic structure lint for /ticket-pickup Phase 2 (step 5.0): checks
that every `### Task N:` section of a superpowers:writing-plans plan is
executable — files, a Run: command with its Expected: line, a commit step —
and that task numbers are 1..N, before any LLM reviewer is dispatched."""

import json
import pathlib
import re
import sys
from typing import Any

_HEADING_RE = re.compile(r"^#{1,3}\s")
_TASK_RE = re.compile(r"^### Task (\d+):")
_FILES_BULLET_RE = re.compile(r"^\s*[-*]\s+(?:Create|Modify|Test|Delete):")
_RUN_RE = re.compile(r"^\s*(?:[-*]\s+)?\**Run:")
_EXPECTED_RE = re.compile(r"^\s*(?:[-*]\s+)?\**Expected:")
_COMMIT_STEP_RE = re.compile(r"^\s*(?:#{4,6}\s|[-*]\s+(?:\[[ xX]\]\s+)?\*\*).*Commit")


def _sections(text: str) -> list[tuple[int, list[str]]]:
    """(task number, lines) per `### Task N:` section. A section ends at the
    next heading of level 3 or shallower; `#` lines inside code fences are
    not headings."""
    sections: list[tuple[int, list[str]]] = []
    in_fence = False
    current: list[str] | None = None
    for line in text.replace("\r\n", "\n").split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence and _HEADING_RE.match(line):
            match = _TASK_RE.match(line)
            current = None
            if match:
                current = []
                sections.append((int(match.group(1)), current))
        if current is not None:
            current.append(line)
    return sections


def _check_task(n: int, lines: list[str]) -> list[tuple[str, str]]:
    """(rule, what's missing) pairs for one task section."""
    problems: list[tuple[str, str]] = []
    files_at = next((i for i, ln in enumerate(lines) if "**Files:**" in ln), None)
    if files_at is None or not any(
        _FILES_BULLET_RE.match(ln) for ln in lines[files_at:]
    ):
        problems.append(
            ("files", "a **Files:** block with a Create:/Modify:/Test:/Delete: path")
        )
    pending = False  # a Run: still waiting for its Expected:
    missing_expected = has_run = False
    for ln in lines:
        if _RUN_RE.match(ln):
            has_run = True
            missing_expected = missing_expected or pending
            pending = True
        elif _EXPECTED_RE.match(ln):
            pending = False
    if not has_run:
        problems.append(("run", "a step with a Run: command"))
    if missing_expected or pending:
        problems.append(("expected", "an Expected: line after each Run:"))
    body = "\n".join(lines)
    if "git commit" not in body and not any(_COMMIT_STEP_RE.match(ln) for ln in lines):
        problems.append(("commit", "a commit step"))
    return problems


def lint(text: str) -> dict[str, Any]:
    sections = _sections(text)
    findings: list[dict[str, Any]] = []
    for n, lines in sections:
        for rule, missing in _check_task(n, lines):
            findings.append(
                {"task": n, "rule": rule, "message": f"Task {n} lacks {missing}"}
            )
    numbers = [n for n, _ in sections]
    if numbers != list(range(1, len(numbers) + 1)) or not numbers:
        findings.append(
            {
                "task": None,
                "rule": "numbering",
                "message": f"task numbers {numbers} are not 1..N in order",
            }
        )
    return {"tasks": len(sections), "findings": findings}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        result = lint(pathlib.Path(args[0]).read_text())
    except Exception as exc:  # noqa: BLE001 — never-crash backstop, mirrors run_state.main
        result = {"error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
