"""Pure decision + plan-section-slicing logic for ticket-pickup's auto-
breakdown feature (ticket #466, T1 of epic #465).

Decides whether a plan gated by adversarial-plan-review's Step 6 change-size
gate should be split into per-task sub-issues ("decompose") or re-run as one
monolithic task via --allow-large ("override"), and slices a single
`### Task N: ...` section verbatim out of an already-written implementation
plan so T2 (#467) can attach it to that task's sub-issue body. No `gh` side
effects here — mirrors gate.py's separation of pure decision logic from the
orchestration/side-effect layer.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any, Literal, TypedDict


class TaskEstimate(TypedDict):
    task: str
    estimated_loc: int
    files: list[str]


def decide(
    tasks: list[TaskEstimate], threshold: int
) -> Literal["decompose", "override"]:
    """`decompose` only when there are >= 2 tasks and every one of them is
    individually under threshold. A single monolithic task, an empty list, or
    any one task already at/over threshold overrides instead — splitting
    would just recreate the same gate problem inside a child ticket."""
    if len(tasks) < 2:
        return "override"
    if any(t["estimated_loc"] >= threshold for t in tasks):
        return "override"
    return "decompose"


_TASK_HEADING_LINE_RE = re.compile(r"^### Task (\d+):")
_FENCE_LINE_RE = re.compile(r"^(`{3,}|~{3,})(.*)$")


def _task_heading_positions(plan_text: str) -> list[tuple[int, int]]:
    """Return (task_number, char_offset) for each `### Task N:` heading line
    that occurs outside a fenced code block. A plan that quotes another
    plan's headings inside a ``` or ~~~ fence (this file's own Task 1 test
    fixture does exactly that) must not have the fenced text mistaken for a
    real section boundary. Per CommonMark's fence-closing rule, a fence only
    closes on a marker using the SAME character with a run length >= the
    opening marker's, and carrying NO info string -- a shorter marker, a
    differently-typed one (e.g. a ``` block quoted inside a ~~~ fence), or one
    trailed by an info string (```text inside an open ``` fence) is just fence
    content, not a close, and must not be mistaken for one."""
    positions: list[tuple[int, int]] = []
    offset = 0
    fence_char: str | None = None
    fence_len = 0
    for line in plan_text.splitlines(keepends=True):
        m_fence = _FENCE_LINE_RE.match(line.strip())
        if m_fence:
            marker, info = m_fence.group(1), m_fence.group(2)
            if fence_char is None:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and not info:
                fence_char, fence_len = None, 0
        elif fence_char is None:
            m = _TASK_HEADING_LINE_RE.match(line)
            if m:
                positions.append((int(m.group(1)), offset))
        offset += len(line)
    return positions


def extract_task_section(plan_text: str, task_number: int) -> str:
    """Return the `### Task <task_number>: ...` heading and everything up to
    (not including) the next `### Task` heading, or to EOF if it's the last
    one. Raises ValueError if no heading matches `task_number` — a silent
    empty-string return would be indistinguishable from "task has no body" —
    or if more than one heading matches it: an ambiguous plan, where silently
    picking the first match would misattribute the wrong body to a sub-issue."""
    headings = _task_heading_positions(plan_text)
    matches = [i for i, (n, _) in enumerate(headings) if n == task_number]
    if not matches:
        raise ValueError(f"no '### Task {task_number}:' heading found in plan")
    if len(matches) > 1:
        raise ValueError(
            f"{len(matches)} '### Task {task_number}:' headings found "
            "in plan (ambiguous)"
        )
    i = matches[0]
    start = headings[i][1]
    end = headings[i + 1][1] if i + 1 < len(headings) else len(plan_text)
    return plan_text[start:end]


def main(argv: list[str] | None = None) -> int:
    """Read `{tasks, threshold}` JSON from stdin, print `{"decision": ...}`.
    `threshold` has no local default: gate.py's `evaluate_gate` is the single
    source of truth for the 300-LOC default, so callers pass the same
    threshold value they got from that gate run rather than this file
    restating it as a second, driftable constant."""
    try:
        payload: dict[str, Any] = json.load(sys.stdin)
        tasks = payload["tasks"]
        threshold = payload["threshold"]
        decision = decide(tasks, threshold)
    except Exception as exc:  # noqa: BLE001 — never-crash backstop, mirrors loop_tier.main
        import traceback

        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}))
        print(traceback.format_exc(), file=sys.stderr)
        return 1

    print(json.dumps({"decision": decision}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
