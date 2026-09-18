"""Structural regression guards for epic #427 (T7, ticket #434): these fail
if the pre-epic behaviors the epic removed — an unconditional all-specialist
plan-review fan-out, or an unbounded self-improvement artifact — silently
reappear. Unlike test_classify_profile.py and
test_self_improvement_cap_filter.py (which test specific mechanisms in
isolation), these assert the *shape* of the default/committed behavior
directly, so a change to either mechanism that quietly restores the old
behavior trips a test even if the narrower unit tests still pass."""

import pathlib

from classify_profile import PROFILES


def test_default_profile_does_not_fan_out_to_all_reviewers() -> None:
    """The standard (no-signal) profile must stay a strict subset of the
    full five-reviewer set. If this ever fails, /ticket-pickup's Phase 2 has
    regressed to dispatching all five plan-review specialists on every
    routine ticket, defeating T3's entire purpose."""
    full_set = set(PROFILES["architecture"])
    assert full_set == {
        "completeness",
        "feasibility",
        "alternatives",
        "scope",
        "risk",
    }
    assert set(PROFILES["standard"]) < full_set


def test_skill_md_still_bounds_self_improvement_artifact_by_count() -> None:
    """T6 added a count cap (40 most-recent items) alongside the pre-existing
    ~200KB byte cap in Phase 6's self-improvement context builder prompt.
    This reads the actual SKILL.md text (not test_self_improvement_cap_filter.py's
    standalone copy of the filter) so an edit that removes the cap from the
    real prompt trips this test even if that standalone copy is untouched."""
    skill_md = (
        pathlib.Path(__file__).parent.parent.parent
        / "skills"
        / "ticket-pickup"
        / "SKILL.md"
    ).read_text()
    assert "sort_by(.createdAt" in skill_md
    assert ".[0:40]" in skill_md
    assert "~200 KB" in skill_md
