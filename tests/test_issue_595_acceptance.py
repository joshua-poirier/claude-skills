"""Acceptance tests for #595: Phase 4 verdict checks live in validate_verdicts.py."""

from __future__ import annotations

from pathlib import Path

SKILL_MD = (
    Path(__file__).resolve().parent.parent
    / "adversarial-plan-review"
    / "skills"
    / "adversarial-plan-review"
    / "SKILL.md"
)
TEXT = SKILL_MD.read_text(encoding="utf-8")


def test_hand_rendered_summary_and_completeness_text_removed() -> None:
    # grep count of 'Accepted: <N> | Modified: <N>' and '### Completeness check' is 0
    assert TEXT.count("Accepted: <N> | Modified: <N>") == 0
    assert TEXT.count("### Completeness check") == 0


def test_missing_verdicts_error_block_kept_once() -> None:
    # `grep -c 'Error: plan-reviser did not return verdicts' SKILL.md` prints 1
    assert TEXT.count("Error: plan-reviser did not return verdicts") == 1


def test_validation_json_referenced_at_least_twice() -> None:
    # `grep -c 'validation.json' SKILL.md` prints at least 2
    assert TEXT.count("validation.json") >= 2
