"""Acceptance checks for ticket #592: plan passed by path."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "adversarial-plan-review"
SKILL = (ROOT / "skills/adversarial-plan-review/SKILL.md").read_text()
CONTRACTS = (ROOT / "references/contracts.md").read_text()
AGENTS = {p.name: p.read_text() for p in sorted((ROOT / "agents").glob("*.md"))}


def test_skill_has_no_inline_plan_content_placeholder():
    # criterion: grep -c '<plan.content>' on SKILL.md prints 0
    assert "<plan.content>" not in SKILL


def test_skill_has_five_plan_payload_objects():
    # criterion: grep -c '"plan": {' on SKILL.md prints 5
    assert sum(line.count('"plan": {') > 0 for line in SKILL.splitlines()) == 5


def test_agents_do_not_reference_content_field():
    # criterion: grep -n '"content"' adversarial-plan-review/agents/*.md prints nothing
    assert AGENTS
    assert [n for n, t in AGENTS.items() if '"content"' in t] == []


def test_every_agent_references_plan_path():
    # criterion: grep -L 'plan.path' adversarial-plan-review/agents/*.md prints nothing
    assert [n for n, t in AGENTS.items() if "plan.path" not in t] == []


def test_contracts_has_no_path_content_pair():
    # criterion: grep -n 'path, content' on contracts.md prints nothing
    assert "path, content" not in CONTRACTS
