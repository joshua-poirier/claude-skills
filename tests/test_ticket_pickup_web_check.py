"""Content guard for ticket-pickup's Phase 6 web check (ticket #514).

Pins the gate order, the PR-body section, the never-block rule and the
epic-pickup stack-tip step so a later edit cannot silently drop them.
Mirrors tests/test_ticket_pickup_acceptance_tests.py.
"""

from __future__ import annotations

import functools
import inspect
import sys
from pathlib import Path

from tests._ticket_pickup_text import ticket_pickup_text

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "epic-pickup" / "scripts") not in sys.path:
    sys.path.append(str(REPO_ROOT / "epic-pickup" / "scripts"))
import epic_runner  # noqa: E402

if str(REPO_ROOT / "ticket-pickup" / "scripts") not in sys.path:
    sys.path.append(str(REPO_ROOT / "ticket-pickup" / "scripts"))
import pickup_runner  # noqa: E402

RUNNER = Path(pickup_runner.__file__).read_text(encoding="utf-8")

SKILL = REPO_ROOT / "ticket-pickup" / "skills" / "ticket-pickup" / "SKILL.md"
SCRIPT = REPO_ROOT / "ticket-pickup" / "scripts" / "web_check.py"
SUMMARY = REPO_ROOT / "ticket-pickup" / "scripts" / "summary.py"

_HEADING = "### Web check"


@functools.cache  # safe: no test mutates the SKILL.md files
def _text(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    if path == SKILL:
        return ticket_pickup_text()
    return path.read_text(encoding="utf-8")


def _block() -> str:
    text = _text(SKILL)
    start = text.index(_HEADING)
    return text[start : text.index("\n### ", start + len(_HEADING))]


def test_flag_in_argument_table():
    text = _text(SKILL)
    assert "`--skip-web-check`" in text[: text.index("## Step 2")]


def test_section_between_persistence_and_context_builder():
    text = _text(SKILL)
    assert text.count(_HEADING) == 1
    assert text.index("### Acceptance test persistence") < text.index(_HEADING)
    assert (
        RUNNER.index('("acceptance", _acceptance')
        < RUNNER.index('("persistence", _persistence')
        < RUNNER.index('("web_check", _web_check')
        < RUNNER.index('("context_builder", _context_builder')
    )


def test_gates_in_order_with_skip_line():
    runner = inspect.getsource(pickup_runner._web_check)
    assert '[*script, "gate",' in runner
    assert 'f"skipped: {reason}"' in runner
    source = _text(SCRIPT)
    reasons = [
        '"--skip-web-check"',
        '"ticket has needs-desktop-check"',
        '"no web-check skill in this repo"',
        '"no UI files in the diff"',
    ]
    positions = [source.index(r) for r in reasons]
    assert positions == sorted(positions)


def test_pr_body_section_written_via_file():
    runner = inspect.getsource(pickup_runner._web_check)
    assert '[*script, "record", "--table-file",' in runner
    assert '".context" / "web-check-table.md"' in runner
    assert '"## Web check"' in _text(SCRIPT)
    assert '"--body-file"' in _text(SCRIPT)


def test_no_inline_gate_shell():
    block = _block()
    assert "grep -Fxq needs-desktop-check" not in block
    assert "frontend/apps/web/src" not in block


def test_never_blocks_and_leaves_phase6_status_alone():
    runner = inspect.getsource(pickup_runner._web_check)
    assert "_best_effort(halt)" in runner
    assert "state=None" in runner
    assert "web check failed; continuing." in _text(SCRIPT)


def test_run_continues_after_skill_returns():
    block = _block()
    invoke = block.index("invoke the `web-check` skill via the `Skill` tool")
    assert block.index("is not the end of this run", invoke) > invoke
    prompt = inspect.getsource(epic_runner.web_check_child)
    assert "wait for its result table" in prompt


def test_fail_leads_terminal_summary_and_criterion_not_met():
    source = _text(SUMMARY)
    assert source.index("WEB CHECK FAIL") < source.index("Ticket pickup complete.")
    assert '_web_check, "web_check")' in RUNNER
    assert 'notes="web check FAIL"' in RUNNER


def test_epic_pickup_runs_one_stack_tip_check():
    tip = inspect.getsource(epic_runner._stack_tip_check)
    assert "[Ww]eb check: *#" in tip
    assert ".claude/skills/web-check/SKILL.md" in tip
    assert 'f"epic-{epic}.web-check"' in tip
    assert inspect.getsource(epic_runner._finish).count("_stack_tip_check(") == 1
    # guards before the checkout: branch allowlist and a clean tree
    checkout = tip.index('sh(["git", "checkout", tip])')
    assert tip.index("epic_node.ALLOWLIST.fullmatch(tip)") < checkout
    assert tip.index('"git", "status", "--porcelain"') < checkout
