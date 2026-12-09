"""Acceptance test for issue #734: one behaviour for a failed snapshot cp."""

from __future__ import annotations

import re
from pathlib import Path

SKILL_MD = (
    Path(__file__).resolve().parent.parent
    / "adversarial-plan-review"
    / "skills"
    / "adversarial-plan-review"
    / "SKILL.md"
)


def _section() -> str:
    text = SKILL_MD.read_text(encoding="utf-8")
    heading = re.search(r"^### Validate verdicts", text, re.M)
    assert heading
    return text[heading.start() :].split("\n## ", 1)[0]


def test_failed_snapshot_cp_has_exactly_one_described_behaviour() -> None:
    """The `### Validate verdicts` section describes exactly one behaviour for a failed snapshot `cp`."""
    cp_lines = [ln for ln in _section().splitlines() if "snapshot `cp` failed" in ln]
    assert len(cp_lines) == 1
    assert "--skip-evidence" in cp_lines[0]
    assert "delete `validation.json`" not in cp_lines[0]
