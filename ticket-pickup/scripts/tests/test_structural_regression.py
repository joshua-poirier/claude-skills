"""Structural regression guards for epic #427 (T7, ticket #434): these fail
if the pre-epic behaviors the epic removed — an unconditional all-specialist
plan-review fan-out, or an unbounded self-improvement artifact — silently
reappear. Unlike test_classify_profile.py and
test_self_improvement_cap_filter.py (which test specific mechanisms in
isolation), these assert the *shape* of the default/committed behavior
directly, so a change to either mechanism that quietly restores the old
behavior trips a test even if the narrower unit tests still pass."""

import pathlib

import recurrence
from classify_profile import PROFILES
from test_self_improvement_cap_filter import CAP_FILTER

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent
    / "skills"
    / "ticket-pickup"
    / "SKILL.md"
).read_text()


def test_default_profile_does_not_fan_out_to_all_reviewers() -> None:
    """The standard (no-signal) profile must stay a strict subset of the
    full five-reviewer set, and Phase 2 must pass the classifier's choice
    through rather than hardcoding a roster. If either fails,
    /ticket-pickup's Phase 2 has regressed to dispatching all five
    plan-review specialists on every routine ticket, defeating T3's entire
    purpose."""
    full_set = set(PROFILES["architecture"])
    assert full_set == {
        "completeness",
        "feasibility",
        "alternatives",
        "scope",
        "risk",
    }
    assert set(PROFILES["standard"]) < full_set
    assert "--reviewers <reviewers, comma-joined>" in SKILL_MD


def test_skill_md_still_bounds_self_improvement_artifact_by_count() -> None:
    """T6 added a count cap (40 most-recent items) to Phase 6's
    self-improvement context builder prompt. Asserting the whole filter (not
    fragments of it, which also appear in the surrounding prose) against the
    real SKILL.md text is what makes this catch a revert; it also pins
    test_self_improvement_cap_filter.py's verbatim copy to the live prompt,
    so the two cannot drift apart silently."""
    assert CAP_FILTER in SKILL_MD


def test_improve_review_siblings_search_backlog_before_filing() -> None:
    """Ticket #474: siblings 2a/2b must search the backlog (--state all)
    before filing, and their filing commands must carry priority: medium —
    otherwise every coverage gap gets refiled as a fresh duplicate on every
    --improve-review run (the exact regrowth the 2026-09-20 170-issue triage
    was meant to stop)."""
    assert (
        SKILL_MD.count("gh issue list --repo Lubricate-AI/claude-skills --state all")
        == 2
    )
    assert SKILL_MD.count('--label "priority: medium"') == 2
    assert "recurrence.py" in SKILL_MD


def test_skill_md_recurrence_invocations_pass_every_required_cli_flag() -> None:
    """SKILL.md's prose is the only caller of recurrence.py, so a flag rename
    that updates build_parser() but not the prose breaks the live
    --improve-review flow with a fully green suite. Derive the expected flags
    from the parser itself rather than restating them, so the two cannot
    drift."""
    required = {
        action.option_strings[0]
        for action in recurrence.build_parser()._actions
        if action.required and action.option_strings
    }
    assert required
    blocks = [
        chunk.split("```")[0] for chunk in SKILL_MD.split("scripts/recurrence.py")[1:]
    ]
    assert len(blocks) == 2, "expected one invocation block in each of siblings 2a/2b"
    for block in blocks:
        assert required <= set(block.split()), sorted(required - set(block.split()))


def test_improve_review_siblings_use_disjoint_recurrence_temp_files() -> None:
    """Siblings 2a and 2b run concurrently and both shell out to recurrence.py.
    Unindexed, un-namespaced temp filenames would let one sibling `cat` the
    other's --pr-url/--source-url value and post it against the wrong issue on
    a public tracker, with no automated undo."""
    for stem in ("recurrence-pr-url", "recurrence-source-url"):
        assert SKILL_MD.count(f".context/{stem}-<n>.txt") == 2
        assert SKILL_MD.count(f".context/{stem}-2b-<n>.txt") == 2
        assert f".context/{stem}.txt" not in SKILL_MD
