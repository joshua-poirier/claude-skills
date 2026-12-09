"""Acceptance tests for #633: /epic-pickup launches epic_runner.py."""

from pathlib import Path

SKILL = Path(__file__).resolve().parents[2] / "skills" / "epic-pickup" / "SKILL.md"


def test_skill_md_has_no_skill_tool_invocation_of_ticket_pickup():
    """SKILL.md has no `Skill`-tool invocation of `ticket-pickup:ticket-pickup`"""
    assert "ticket-pickup:ticket-pickup" not in SKILL.read_text()


def test_skill_md_launches_runner_start_and_reports_status():
    """SKILL.md contains `epic_runner.py start` and `status`"""
    text = SKILL.read_text()
    assert "epic_runner.py start" in text
    assert "epic_runner.py status" in text
