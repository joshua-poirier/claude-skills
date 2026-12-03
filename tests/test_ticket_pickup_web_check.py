"""Content guard for ticket-pickup's Phase 6 web check (ticket #514).

Pins the gate order, the PR-body section, the never-block rule and the
epic-pickup stack-tip step so a later edit cannot silently drop them.
Mirrors tests/test_ticket_pickup_acceptance_tests.py.
"""

from __future__ import annotations

import functools
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL = REPO_ROOT / "ticket-pickup" / "skills" / "ticket-pickup" / "SKILL.md"
EPIC = REPO_ROOT / "epic-pickup" / "skills" / "epic-pickup" / "SKILL.md"

_HEADING = "### Web check"


@functools.cache  # safe: no test mutates the SKILL.md files
def _text(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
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
    needles = [
        "`--skip-web-check`",
        "needs-desktop-check",
        ".claude/skills/web-check/SKILL.md",
        "frontend/apps/web/src",
        "frontend/packages/ui",
    ]
    positions = [block.index(n) for n in needles]
    assert positions == sorted(positions)
    assert "Web check skipped:" in block


def test_pr_body_section_written_via_file():
    block = _block()
    assert "## Web check" in block
    assert "gh pr edit" in block
    assert "--body-file" in block


def test_never_blocks_and_leaves_phase6_status_alone():
    block = _block()
    assert "best-effort" in block
    assert "phase6" in block
    assert "Warning: web check failed; continuing." in block
    # a git diff failure must warn, not read as "no UI files"
    assert '...HEAD); then echo "Warning: web check failed; continuing."' in block


def test_run_continues_after_skill_returns():
    block = _block()
    invoke = block.index("invoke the `web-check` skill via the `Skill` tool")
    assert block.index("is not the end of this run", invoke) > invoke
    step6 = _text(EPIC)[_text(EPIC).index("## Step 6") :]
    invoke = step6.index("Invoke the `web-check` skill via the `Skill` tool")
    assert step6.index("is not the end of this run", invoke) > invoke


def test_fail_leads_terminal_summary_and_criterion_not_met():
    text = _text(SKILL)
    summary = text[text.index("## Terminal summary") :]
    assert summary.index("WEB CHECK FAIL") < summary.index("Ticket pickup complete.")
    assert "`Met`" in _block()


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
