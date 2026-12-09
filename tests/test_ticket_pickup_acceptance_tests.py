"""Content guard for ticket-pickup persisted acceptance tests (ticket #394).

Phase 6 of the ticket-pickup skill assesses acceptance criteria once with an LLM.
The "Acceptance test persistence" step additionally encodes every `Met` criterion
that is mechanically checkable into a committed `test_issue_<N>_acceptance.*` file,
so it is re-checked on every future test run. The step is best-effort, hermetic,
and guarded by runner-side invariants (baseline delta, denylist, staged-set
check) rather than trusting the sub-agent.

These string assertions pin those guards and the outcome tokens so a later edit
cannot silently drop them. Mirrors tests/test_ticket_pickup_sibling_2a.py.
"""

from __future__ import annotations

import functools
import re
from pathlib import Path

from tests._ticket_pickup_text import RUNNER, runner_def, ticket_pickup_text

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL = REPO_ROOT / "ticket-pickup" / "skills" / "ticket-pickup" / "SKILL.md"
GUARD = REPO_ROOT / "ticket-pickup" / "scripts" / "acceptance_test_guard.py"

_HEADING = "### Acceptance test persistence"
_PERSISTENCE = (
    runner_def("_persisted") + runner_def("_commit_test") + runner_def("_persistence")
)


@functools.cache  # safe: no test mutates SKILL.md
def _full_text() -> str:
    assert SKILL.is_file(), f"expected file missing: {SKILL}"
    return ticket_pickup_text()


def _block() -> str:
    """The text from the persistence heading to the next `### ` heading.

    Anchoring assertions to this block keeps the guards from being satisfied by
    unrelated prose elsewhere in the file.
    """
    text = _full_text()
    start = text.index(_HEADING)
    end = text.index("\n### ", start + len(_HEADING))
    return text[start:end]


def test_heading_between_criteria_check_and_context_builder():
    text = _full_text()
    assert text.count(_HEADING) == 1
    assert text.index("### Acceptance criteria check") < text.index(_HEADING)
    assert RUNNER.index('("persistence", _persistence') < RUNNER.index(
        '("context_builder", _context_builder'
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
    assert "os.environ" in block
    assert "env -i" in block
    assert "git ls-files" in block
    assert "--collect-only" in block
    assert '[*guard, "baseline"' in _PERSISTENCE
    assert '[*guard, "finalize"' in _PERSISTENCE
    assert '"--reported-path-file"' in _PERSISTENCE
    source = GUARD.read_text(encoding="utf-8")
    assert "--porcelain" in source
    assert '"--cached"' in source


def test_outcome_table_unchanged():
    for token in (
        '"skipped: no criteria marked Met"',
        'report.startswith("skipped: ")',
        '"already present"',
        '"not committed"',
        'f"committed: {path}"',
        '"warning: failed (committed locally, push failed)"',
        '"warning: failed"',
    ):
        assert token in _PERSISTENCE, token


def test_commit_via_auto_commit_best_effort():
    assert '"auto_commit.py"' in RUNNER
    assert '"-F"' in runner_def("_auto_commit")
    for guard in (
        '"committed"',
        "committed locally, push failed",
        "_best_effort(halt)",
        '"phase6"',
    ):
        assert guard in _PERSISTENCE, guard


def test_telemetry_purpose_listed():
    runner = (REPO_ROOT / "ticket-pickup" / "scripts" / "pickup_runner.py").read_text()
    assert re.search(r'"acceptance_persistence",\s+"phase6",\s+"sonnet"', runner)


def test_outcome_tokens_recorded_and_summary_delegated():
    """The rendered Phase 6 line is covered by scripts/tests/test_summary.py."""
    for token in (
        "committed",
        "already present",
        "skipped",
        "not committed",
        "warning: failed",
    ):
        assert token in _PERSISTENCE, token
    assert '("persistence", _persistence, "acceptance_test")' in RUNNER
    text = _full_text()
    assert "summary.py" in text[text.index("## Terminal summary") :]
