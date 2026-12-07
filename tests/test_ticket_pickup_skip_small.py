"""Content guard for the small-plan review skip (ticket #519)."""

from __future__ import annotations

import functools
from pathlib import Path

from tests._ticket_pickup_text import ticket_pickup_text

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL = REPO_ROOT / "ticket-pickup" / "skills" / "ticket-pickup" / "SKILL.md"
PLAN_REVIEW_SKILL = (
    REPO_ROOT
    / "adversarial-plan-review"
    / "skills"
    / "adversarial-plan-review"
    / "SKILL.md"
)


@functools.cache  # safe: no test mutates SKILL.md
def _text() -> str:
    assert SKILL.is_file(), f"expected file missing: {SKILL}"
    return ticket_pickup_text()


def _phase2() -> str:
    text = _text()
    start = text.index("## Phase 2")
    end = text.index("## Phase 3")
    return text[start:end]


def test_no_skip_small_flag_in_argument_table() -> None:
    text = _text()
    assert "`--no-skip-small`" in text[: text.index("## Step 2")]


def test_step6_passes_skip_below_only_for_standard_profile() -> None:
    phase2 = _phase2()
    assert "--skip-below 60" in phase2
    assert 'profile == "standard"' in phase2
    assert "`--full-review`" in phase2 and "`--no-skip-small`" in phase2


def test_step7_continues_on_skipped_small() -> None:
    phase2 = _phase2()
    assert "Plan review skipped:" in phase2
    assert "`skipped-small`" in phase2


def test_terminal_summary_marks_skipped_review() -> None:
    summary = REPO_ROOT / "ticket-pickup" / "scripts" / "summary.py"
    assert "plan review skipped (small)" in summary.read_text(encoding="utf-8")
    assert "--key plan_review_skipped" in _phase2()


def test_improve_review_handles_skipped_small_record() -> None:
    src = (
        REPO_ROOT / "ticket-pickup" / "scripts" / "build_self_improvement.py"
    ).read_text(encoding="utf-8")
    # The skip check must run before the redaction step, which fails on the
    # missing ledger.
    assert src.index(
        "Plan-review record: skipped-small — no ledger/verdicts"
    ) < src.index("for path in (_LEDGER, _VERDICTS)")
    sibling_2b = (
        REPO_ROOT / "ticket-pickup" / "agents" / "plan-review-improvement.md"
    ).read_text(encoding="utf-8")
    assert "`Plan-review record: skipped-small — <reason>`" in sibling_2b
    # No reviewer ran, so 2b must not file reviewer-prompt gaps for any signal.
    assert "no-op for all three signals — the `--skip-below`" in sibling_2b


def test_plan_review_skill_wires_skip_small() -> None:
    text = PLAN_REVIEW_SKILL.read_text(encoding="utf-8")
    assert 'scripts/gate.py" --estimate-file' in text
    assert "from gate import" not in text
    skip_line = "Plan review skipped: estimated <estimated_loc_total> LOC is below"
    assert skip_line in text
    # The skip block must sit before the proceed block, and the outcome must be
    # routed in the metrics section.
    skip_block = text.index("### If skipped")
    assert skip_block < text.index("### Else (neither gated nor skipped)")
    assert text.count("skipped-small") >= 4


def test_plan_review_skill_guards_skip_below_argument() -> None:
    text = PLAN_REVIEW_SKILL.read_text(encoding="utf-8")
    assert "`^[1-9][0-9]*$`" in text
    assert "Error: --skip-below must be a positive integer" in text
