"""Acceptance test for issue #733: no runner-owned steps left in phase-6/6b."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "ticket-pickup"
PHASES = ROOT / "skills" / "ticket-pickup" / "phases"
RUNNER = ROOT / "scripts" / "pickup_runner.py"

RUNNER_OWNED = re.compile(
    r"verify_probes|record-acceptance|acceptance_test_guard|web_check\.py"
    r"|record-note|build_self_improvement"
)
STALE_RUNNER_TEXT = (
    "Skip the archive and run-state lines",
    "tells the child to write phase3archive",
    "may write phase5 itself",
)


def test_phase_6_files_hold_no_runner_owned_steps() -> None:
    """Criterion 1: grep for runner-owned script names in phase-6/6b finds none."""
    for name in ("phase-6.md", "phase-6b.md"):
        hits = RUNNER_OWNED.findall((PHASES / name).read_text(encoding="utf-8"))
        assert hits == [], (name, hits)


def test_runner_has_no_stale_phase_file_descriptions() -> None:
    """Criterion 2: grep for the stale phrases in pickup_runner.py finds none."""
    text = RUNNER.read_text(encoding="utf-8")
    assert [s for s in STALE_RUNNER_TEXT if s in text] == []


def test_runner_step_text_names_existing_phase_sections() -> None:
    """Criterion 3: every phase-6/6b section a runner step text names exists."""
    text = RUNNER.read_text(encoding="utf-8")
    refs = re.findall(
        r'the "([^"]+)" (?:sub-agent task in|section of) (phase-6b?\.md)', text
    )
    refs = [r for r in refs if "{" not in r[0]]
    assert refs
    for title, fname in refs:
        headings = re.findall(
            r"^#+\s*(.*?)\s*(?:\[.*\])?\s*$",
            (PHASES / fname).read_text(encoding="utf-8"),
            re.M,
        )
        assert any(h.lower().startswith(title.lower()) for h in headings), (
            title,
            fname,
        )
