"""Acceptance contracts for issue #597 not covered by test_emit_metrics_wiring.py."""

from __future__ import annotations

from pathlib import Path

SKILL_MD = (
    Path(__file__).resolve().parent.parent
    / "adversarial-plan-review"
    / "skills"
    / "adversarial-plan-review"
    / "SKILL.md"
)


def _read() -> str:
    return SKILL_MD.read_text(encoding="utf-8")


def test_no_emit_routing_section() -> None:
    """Criterion: no `### Emit routing` in SKILL.md."""
    assert "### Emit routing" not in _read()


def test_design_history_text_removed() -> None:
    """Criterion: design-history text ('deliberate, accepted') gone from SKILL.md."""
    assert "deliberate, accepted" not in _read()


def test_timestamp_uses_date_u() -> None:
    """Criterion: `date -u` present in SKILL.md."""
    assert "date -u" in _read()
