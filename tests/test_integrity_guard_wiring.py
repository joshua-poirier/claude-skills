"""Content guard for the working-tree integrity guard wiring (claude-skills#422)."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_MD = (
    REPO_ROOT
    / "adversarial-plan-review"
    / "skills"
    / "adversarial-plan-review"
    / "SKILL.md"
)
INTEGRITY_GUARD = (
    REPO_ROOT / "adversarial-plan-review" / "scripts" / "integrity_guard.py"
)

GUARD_SECTION_HEADING = "## Working-tree integrity guard"
GUARD_BACK_REFERENCE = "Apply the Working-tree integrity guard"
# One back-reference per dispatch site: Step 6 (estimator), Phase 1 (triage),
# Phase 2 (five specialist reviewers, guarded as one parallel batch), Phase 3
# (meta-critic), Phase 4 (plan-reviser) = 5 sites, each referencing the guard
# twice (before dispatch, after return) = 10. This must be an exact count,
# not a floor: a floor would silently tolerate two dropped dispatch-site
# guards. The phrase is distinct from the bare heading, which also appears
# in the "Pick outcome" list entry and the "Emit routing" bullet — neither
# of those is a dispatch-site bracket, so they must NOT be counted here.
EXPECTED_GUARD_REFERENCES = 10


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def test_integrity_guard_is_runnable_as_a_script() -> None:
    text = _read(INTEGRITY_GUARD)
    assert '__name__ == "__main__"' in text, (
        "integrity_guard.py must be runnable as a script — SKILL.md invokes "
        "it via `python3 integrity_guard.py snapshot|diff` (issue #422)"
    )


def test_skill_defines_the_guard_before_first_use() -> None:
    text = _read(SKILL_MD)
    guard_section = text.find(GUARD_SECTION_HEADING)
    step_6 = text.find("## Step 6")
    assert guard_section != -1, f"SKILL.md must define {GUARD_SECTION_HEADING!r}"
    assert step_6 != -1, "SKILL.md must contain '## Step 6'"
    assert guard_section < step_6, (
        "the integrity guard section must be defined before Step 6, its "
        "first caller (issue #422)"
    )


def test_skill_references_the_guard_at_every_dispatch_site() -> None:
    text = _read(SKILL_MD)
    count = len(re.findall(re.escape(GUARD_BACK_REFERENCE), text))
    assert count == EXPECTED_GUARD_REFERENCES, (
        f"expected exactly {EXPECTED_GUARD_REFERENCES} occurrences of "
        f"{GUARD_BACK_REFERENCE!r} in SKILL.md (before/after bracket at each "
        f"of 5 dispatch sites), found {count} — a mismatch means a "
        f"dispatch-site guard was added or dropped without updating this "
        f"pin (issue #422)"
    )


def test_skill_references_the_known_issue() -> None:
    text = _read(SKILL_MD)
    assert "422" in text, (
        "the integrity-violation error message should point operators at "
        "the known Claude Code harness issue (claude-skills#422)"
    )


def test_skill_emits_run_metrics_on_integrity_violation() -> None:
    """The violation abort is NOT a pre-flight abort like Step 2's plan-file
    validation failure — by the time any of the five guard sites runs, Step 4
    has already written run.json and incremented agent_dispatches, the same
    lifecycle point where the Step 6 gate's own 'decompose-required' exit
    already emits a record. Pin that the guard section routes its violation
    exit through the existing '## Emit run metrics' step with a dedicated
    outcome, so evidence of the incident class this plan targets isn't the
    one terminal exit past Step 4 with no durable trace."""
    text = _read(SKILL_MD)
    guard_start = text.find(GUARD_SECTION_HEADING)
    next_heading = text.find("\n## ", guard_start + len(GUARD_SECTION_HEADING))
    guard_body = text[guard_start : next_heading if next_heading != -1 else len(text)]
    # A combined pattern, not two independent substring checks: a decoy
    # sentence could keep both phrases present in guard_body without the
    # guard actually emitting the record (e.g. "TODO: still need to route
    # this through Emit run metrics for outcome integrity-violation, not
    # wired yet"). Require the two phrases to co-occur within one sentence
    # naming the causal relationship. Split on sentence boundaries (rather
    # than a `[^.]*` gap, which matches across newlines/paragraphs and admits
    # unrelated bullet points with no intervening period) and reject a
    # sentence containing a negation between the two phrases, so a sentence
    # that *denies* the wiring (e.g. "does NOT Emit run metrics with
    # outcome = ...") cannot satisfy the assertion.
    sentences = re.split(r"(?<=[.!?])\s+", guard_body)
    negation = re.compile(
        r"\b(not|never|doesn't|does not|won't|isn't)\b", re.IGNORECASE
    )
    phrase_pattern = re.compile(
        r'Emit run metrics.*?outcome\s*=\s*"integrity-violation"'
        r'|outcome\s*=\s*"integrity-violation".*?Emit run metrics'
    )
    matched = any(
        phrase_pattern.search(sentence) and not negation.search(sentence)
        for sentence in sentences
    )
    assert matched, (
        "the guard section must state, in one sentence with no negation, "
        "that its violation exit emits a run-metrics record with "
        "outcome = 'integrity-violation' via the existing "
        "'## Emit run metrics' shared step (issue #422)"
    )


def test_run_metrics_vocabulary_includes_integrity_violation() -> None:
    """Companion to the SKILL.md text guard above: the outcome value it
    promises must actually be accepted by run_metrics.py, or the emit call
    would raise ValueError the first time this path is exercised for real."""
    import sys

    sys.path.insert(0, str(REPO_ROOT / "adversarial-plan-review" / "scripts"))
    from run_metrics import _VALID_OUTCOMES

    assert "integrity-violation" in _VALID_OUTCOMES["adversarial-plan-review"]
