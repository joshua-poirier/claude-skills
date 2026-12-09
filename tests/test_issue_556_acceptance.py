"""Acceptance tests for #556: SKILL.md uses telemetry start/end, no warning wrappers."""

from __future__ import annotations

import re
from pathlib import Path

from tests._ticket_pickup_text import ticket_pickup_text

RUNNER = (
    Path(__file__).resolve().parent.parent
    / "ticket-pickup"
    / "scripts"
    / "pickup_runner.py"
).read_text(encoding="utf-8")


def _text() -> str:
    return ticket_pickup_text()


def test_no_inline_warning_wrappers() -> None:
    # "`grep -c '\|\| echo "Warning' SKILL.md` prints `0`"
    assert _text().count('|| echo "Warning') == 0


def test_no_hand_rolled_timing() -> None:
    # "`grep -c 'time.monotonic' SKILL.md` prints `0`"
    assert "time.monotonic" not in _text()


def test_uses_start_end_not_record_call() -> None:
    # "`grep -c 'record-call' SKILL.md` prints `0`"; the runner now records
    # each child through telemetry.record_child, which stamps its own timing.
    assert "record-call" not in _text()
    assert "telemetry.record_child(" in RUNNER


def test_step4_section_is_compact() -> None:
    # The compactness bound now guards the "Launch the runner" section.
    lines = _text().splitlines()
    start = next(
        i for i, ln in enumerate(lines) if ln.startswith("## Launch the runner")
    )
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    assert end - start <= 25


def test_previously_recorded_purposes_still_present() -> None:
    # "Every purpose string previously recorded still appears"
    text = _text()
    for purpose in (
        "adversarial-review-shim",
        "acceptance-criteria",
        "acceptance-tests",
        "loop-review",
        "plan-review-improvement-2b",
        "review-improvement-2a",
    ):
        assert re.search(rf"--purpose\s+{re.escape(purpose)}\b", text), purpose
    # The context builder is a script step, not a model dispatch.
    assert "--purpose context-builder" not in text
