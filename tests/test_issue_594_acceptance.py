"""Acceptance guards for issue #594."""

from __future__ import annotations

from pathlib import Path

SKILL_MD = (
    Path(__file__).resolve().parent.parent
    / "adversarial-plan-review"
    / "skills"
    / "adversarial-plan-review"
    / "SKILL.md"
)


def test_user_facing_messages_remain_in_skill() -> None:
    """Both user-facing messages remain in SKILL.md."""
    text = SKILL_MD.read_text(encoding="utf-8")
    assert "No findings this run. Plan looks good." in text
    assert "Findings written to .adversarial-plan-review/ledger.json" in text
