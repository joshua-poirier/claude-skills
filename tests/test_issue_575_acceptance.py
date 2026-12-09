"""Acceptance tests for #575: ticket-pickup phases 4-6 live in phase files, not
SKILL.md."""

from __future__ import annotations

import re
from pathlib import Path

SKILL = (
    Path(__file__).resolve().parents[1]
    / "ticket-pickup"
    / "skills"
    / "ticket-pickup"
    / "SKILL.md"
)


def _headings() -> list[str]:
    return re.findall(r"^## .*$", SKILL.read_text(encoding="utf-8"), flags=re.MULTILINE)


def test_no_phase_or_terminal_summary_headings():
    """SKILL.md has no `## Phase ` heading and no `## Terminal summary` heading."""
    for h in _headings():
        assert not h.startswith("## Phase ")
        assert not h.startswith("## Terminal summary")


def test_skill_md_keeps_arguments_steps_runner_launch_and_phase_loop():
    """SKILL.md still contains the argument table with the literal `--base <ref>`,
    Steps 1-3, the runner launch, and the Phase loop."""
    text = SKILL.read_text(encoding="utf-8")
    assert "--base <ref>" in text
    joined = "\n".join(_headings())
    for step in ("Step 1", "Step 2", "Step 3"):
        assert step in joined
    assert "Launch the runner" in joined
    assert "Phase-file loop" in joined
