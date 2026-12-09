"""Acceptance tests for #591.

Dead multi-round and dry-run text removed from plan-review agents.
"""

from __future__ import annotations

import pathlib

PLUGIN = pathlib.Path(__file__).resolve().parent.parent / "adversarial-plan-review"
AGENTS = PLUGIN / "agents"
REVIEWERS = ["alternatives", "completeness", "feasibility", "risk", "scope"]


def _read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


def test_no_prior_issue_identifiers_in_reviewers_or_skill():
    """grep for prior_curated_issues_from_self or prior_issue_actions in the 5
    reviewers and SKILL.md prints nothing"""
    paths = [AGENTS / f"reviewer-{r}.md" for r in REVIEWERS]
    paths.append(PLUGIN / "skills" / "adversarial-plan-review" / "SKILL.md")
    for path in paths:
        text = _read(path)
        assert "prior_curated_issues_from_self" not in text, path
        assert "prior_issue_actions" not in text, path


def test_contracts_md_has_no_prior_curated_issues_from_self():
    """grep -c prior_curated_issues_from_self on contracts.md prints 0"""
    text = _read(PLUGIN / "references" / "contracts.md")
    assert text.count("prior_curated_issues_from_self") == 0


def test_plan_reviser_has_no_dry_run_or_revised_content():
    """grep for dry-run or revised_content in plan-reviser.md prints nothing"""
    text = _read(AGENTS / "plan-reviser.md")
    assert "dry-run" not in text
    assert "revised_content" not in text


def test_agents_have_no_stale_controller_name_or_provisional_schema_note():
    """grep for plan-review-loop-controller or This input schema is provisional in
    agents/ prints nothing"""
    for path in sorted(AGENTS.glob("*.md")):
        text = _read(path)
        assert "plan-review-loop-controller" not in text, path
        assert "This input schema is provisional" not in text, path
