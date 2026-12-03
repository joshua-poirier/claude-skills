"""Content guard for ticket-pickup persisted acceptance tests (ticket #394).

Phase 6 of the ticket-pickup skill assesses acceptance criteria once with an LLM.
The "Acceptance test persistence" step additionally encodes every `Met` criterion
that is mechanically checkable into a committed `test_issue_<N>_acceptance.*` file,
so it is re-checked on every future test run. The step is best-effort, hermetic,
and guarded by controller-side invariants (baseline delta, denylist, staged-set
check) rather than trusting the sub-agent.

These string assertions pin those guards and the outcome tokens so a later edit
cannot silently drop them. Mirrors tests/test_ticket_pickup_sibling_2a.py.
"""

from __future__ import annotations

import functools
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL = REPO_ROOT / "ticket-pickup" / "skills" / "ticket-pickup" / "SKILL.md"

_HEADING = "### Acceptance test persistence"


@functools.cache  # safe: no test mutates SKILL.md
def _full_text() -> str:
    assert SKILL.is_file(), f"expected file missing: {SKILL}"
    return SKILL.read_text(encoding="utf-8")


def _block() -> str:
    """The text from the persistence heading to the next `### ` heading.

    Anchoring assertions to this block keeps the guards from being satisfied by
    unrelated prose elsewhere in the file.
    """
    text = _full_text()
    start = text.index(_HEADING)
    end = text.index("\n### ", start + len(_HEADING))
    return text[start:end]


def _terminal_phase6_line() -> str:
    text = _full_text()
    assert "## Terminal summary" in text
    summary = text[text.index("## Terminal summary") :]
    return next(ln for ln in summary.splitlines() if "Phase 6 —" in ln)


def test_heading_between_criteria_check_and_context_builder():
    text = _full_text()
    assert text.count(_HEADING) == 1
    assert (
        text.index("### Acceptance criteria check")
        < text.index(_HEADING)
        < text.index("### Context builder")
    )


def test_only_met_criteria_encoded_and_ticket_text_untrusted():
    block = _block()
    assert "`Met`" in block
    assert "not encoded" in block
    assert "untrusted" in block
    assert "hermetic" in block


def test_green_twice_under_timeout_or_not_committed():
    block = _block()
    assert "twice" in block
    assert "60" in block
    assert "not committed" in block


def test_controller_invariants():
    block = _block()
    assert "baseline" in block
    assert "git status --porcelain" in block
    assert "git diff --cached --name-only" in block
    assert "os.environ" in block
    assert "env -i" in block
    assert "git ls-files" in block
    assert "--collect-only" in block


def test_commit_via_auto_commit_best_effort():
    block = _block()
    assert '"${CLAUDE_PLUGIN_ROOT}/scripts/auto_commit.py"' in block
    assert "-F .context/commit-message.txt" in block
    assert '"committed"' in block
    assert "best-effort" in block
    assert "phase6" in block
    assert "committed locally, push failed" in block


def test_telemetry_purpose_listed():
    assert "--purpose acceptance-tests --model sonnet" in _full_text()


def test_terminal_summary_phase6_line_has_every_outcome_token():
    line = _terminal_phase6_line()
    for token in (
        "committed",
        "already present",
        "skipped",
        "not committed",
        "warning: failed",
    ):
        assert token in line, token
