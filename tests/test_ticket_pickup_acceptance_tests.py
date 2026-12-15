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
import inspect
import re
import sys
from pathlib import Path

from tests._ticket_pickup_text import ticket_pickup_text

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "ticket-pickup" / "scripts") not in sys.path:
    sys.path.append(str(REPO_ROOT / "ticket-pickup" / "scripts"))
import pickup_runner  # noqa: E402

RUNNER = Path(pickup_runner.__file__).read_text(encoding="utf-8")
SKILL = REPO_ROOT / "ticket-pickup" / "skills" / "ticket-pickup" / "SKILL.md"
GUARD = REPO_ROOT / "ticket-pickup" / "scripts" / "acceptance_test_guard.py"

_HEADING = "### Acceptance test persistence"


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
    assert (
        RUNNER.index('("acceptance", _acceptance')
        < RUNNER.index('("persistence", _persistence')
        < RUNNER.index('("web_check", _web_check')
        < RUNNER.index('("context_builder", _context_builder')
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


def test_lint_step_includes_type_check():
    block = _block()
    assert "formatter, linter and type checker" in block
    assert "`ruff format`, `ruff check` and `pyright`" in block


def test_controller_invariants():
    block = _block()
    assert "os.environ" in block
    assert "scrubbed environment: env -i" in block
    assert "git ls-files" in block
    assert "--collect-only" in block
    runner = inspect.getsource(pickup_runner._persistence)
    assert '"acceptance_test_guard.py"' in runner
    assert '[*guard, "baseline",' in runner
    assert '[*guard, "finalize",' in runner
    assert '"--reported-path-file"' in runner
    source = GUARD.read_text(encoding="utf-8")
    assert "--porcelain" in source
    assert '"--cached"' in source


def test_outcome_table_unchanged():
    for token in (
        '"skipped: no criteria marked Met"',
        'return "warning: failed"',
        "skipped: <reason>",
        "already present",
        'return "not committed"',
        'f"committed: {path}"',
        '"warning: failed (committed locally, push failed)"',
    ):
        assert token in RUNNER, token


def test_commit_via_auto_commit_best_effort():
    auto = inspect.getsource(pickup_runner._auto_commit)
    assert '"auto_commit.py"), "-F"' in auto
    commit = inspect.getsource(pickup_runner._commit_test)
    assert '== "committed"' in commit
    assert "committed locally, push failed" in commit
    persistence = inspect.getsource(pickup_runner._persistence)
    assert "_best_effort(halt)" in persistence
    assert '"phase6"' in persistence


def test_telemetry_purpose_listed():
    runner = (REPO_ROOT / "ticket-pickup" / "scripts" / "pickup_runner.py").read_text()
    assert re.search(r'"acceptance_persistence",\s+"phase6",\s+"sonnet"', runner)


def test_outcome_tokens_recorded_and_summary_delegated():
    """The rendered Phase 6 line is covered by scripts/tests/test_summary.py."""
    source = inspect.getsource(pickup_runner._persistence)
    source += inspect.getsource(pickup_runner._commit_test)
    for token in (
        'f"committed: ',
        "already present",
        '"skipped: ',
        '"not committed"',
        '"warning: failed"',
    ):
        assert token in source, token
    assert '_persistence, "acceptance_test")' in RUNNER
    text = _full_text()
    assert "summary.py" in text[text.index("## Terminal summary") :]
