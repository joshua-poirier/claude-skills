"""Acceptance tests for #556: SKILL.md uses telemetry start/end, no warning wrappers."""

from __future__ import annotations

import pathlib
import re

SKILL = (
    pathlib.Path(__file__).resolve().parent.parent
    / "ticket-pickup"
    / "skills"
    / "ticket-pickup"
    / "SKILL.md"
)


def _text() -> str:
    return SKILL.read_text(encoding="utf-8")


def test_no_inline_warning_wrappers() -> None:
    # "`grep -c '\|\| echo "Warning' SKILL.md` prints `0`"
    assert _text().count('|| echo "Warning') == 0


def test_no_hand_rolled_timing() -> None:
    # "`grep -c 'time.monotonic' SKILL.md` prints `0`"
    assert "time.monotonic" not in _text()


def test_uses_start_end_not_record_call() -> None:
    # "`grep -c 'record-call' SKILL.md` prints `0`, and `telemetry.py start`
    # and `telemetry.py end` each appear at least once"
    text = _text()
    assert "record-call" not in text
    assert re.search(r'telemetry\.py"?\s+start\b', text)
    assert re.search(r'telemetry\.py"?\s+end\b', text)


def test_step4_section_is_compact() -> None:
    # "The Step 4 section (heading to the next `## ` heading) is at most 25 lines"
    lines = _text().splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("## Step 4"))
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
