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


def test_skill_md_still_redacts_untrusted_text_via_extracted_script() -> None:
    """Ticket #473 moved the redaction script out of an inline SKILL.md code
    block into scripts/redact_secrets.py. Nothing else pins that wiring: if
    a call site is dropped, the path placeholder is renamed, or the script is
    re-inlined, every other test still passes while Phase 6 silently stops
    scrubbing untrusted, externally-authored PR text before transcribing it
    into .context/self-improvement.md."""
    assert "<base_dir>/../../scripts/redact_secrets.py" in SKILL_MD
    assert (
        "python3 <redact_secrets_path> /tmp/si-pr.json /tmp/si-inline.json" in SKILL_MD
    )
    assert (
        "python3 <redact_secrets_path> /tmp/si-ledger.json "
        "$([ -f /tmp/si-verdicts.json ] && echo /tmp/si-verdicts.json)" in SKILL_MD
    )
    assert "Write the following to /tmp/redact-secrets.py" not in SKILL_MD
