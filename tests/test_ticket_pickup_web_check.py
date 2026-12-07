"""Content guard for ticket-pickup's Phase 6 web check (ticket #514).

Pins the gate order, the PR-body section, the never-block rule and the
epic-pickup stack-tip step so a later edit cannot silently drop them.
Mirrors tests/test_ticket_pickup_acceptance_tests.py.
"""

from __future__ import annotations

import functools
from pathlib import Path

from tests._ticket_pickup_text import ticket_pickup_text

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL = REPO_ROOT / "ticket-pickup" / "skills" / "ticket-pickup" / "SKILL.md"
EPIC = REPO_ROOT / "epic-pickup" / "skills" / "epic-pickup" / "SKILL.md"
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
    assert (
        text.index("### Acceptance test persistence")
        < text.index(_HEADING)
        < text.index("### Context builder")
    )


def test_gates_in_order_with_skip_line():
    block = _block()
    assert 'web_check.py" gate' in block
    assert "Web check skipped:" in block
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
    block = _block()
    assert "## Web check" in block
    assert 'web_check.py" record' in block
    assert ".context/web-check-table.md" in block
    assert '"--body-file"' in _text(SCRIPT)


def test_no_inline_gate_shell():
    block = _block()
    assert "grep -Fxq needs-desktop-check" not in block
    assert "frontend/apps/web/src" not in block


def test_never_blocks_and_leaves_phase6_status_alone():
    block = _block()
    assert "best-effort" in block
    assert "phase6" in block
    assert "Warning: web check failed; continuing." in block
    assert "web check failed; continuing." in _text(SCRIPT)


def test_run_continues_after_skill_returns():
    block = _block()
    invoke = block.index("invoke the `web-check` skill via the `Skill` tool")
    assert block.index("is not the end of this run", invoke) > invoke
    step6 = _text(EPIC)[_text(EPIC).index("## Step 6") :]
    invoke = step6.index("Invoke the `web-check` skill via the `Skill` tool")
    assert step6.index("is not the end of this run", invoke) > invoke


def test_fail_leads_terminal_summary_and_criterion_not_met():
    source = _text(SUMMARY)
    assert source.index("WEB CHECK FAIL") < source.index("Ticket pickup complete.")
    block = _block()
    assert "record-note" in block and "--key web_check" in block
    assert "`Met`" in block


def test_epic_pickup_runs_one_stack_tip_check():
    text = _text(EPIC)
    step6 = text[text.index("## Step 6") :]
    assert "Web check: #" in step6
    assert ".claude/skills/web-check/SKILL.md" in step6
    assert "epic-<epic>.web-check" in step6
    assert "one time" in step6
    # guards before the checkout: branch allowlist and a clean tree
    checkout = step6.index('git checkout "<tip_branch>"')
    assert step6.index("ref-name allowlist") < checkout
    assert step6.index("git status --porcelain") < checkout
