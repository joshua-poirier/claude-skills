"""Pins /epic-pickup as a launcher for epic_runner.py (#633)."""

import pathlib

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent / "skills" / "epic-pickup" / "SKILL.md"
).read_text()

D1 = (
    "Error: /epic-pickup needs the Claude Code CLI to run its nodes; none was "
    "found on PATH or in $CLAUDE_CODE_EXECPATH."
)


def _step4() -> str:
    start = SKILL_MD.index("## Step 4")
    return SKILL_MD[start : SKILL_MD.index("\n## ", start + 1)]


def test_no_in_session_ticket_pickup_invocation() -> None:
    assert "Skill: ticket-pickup" not in SKILL_MD
    assert "ticket-pickup:ticket-pickup" not in SKILL_MD


def test_launch_section_names_start_and_status() -> None:
    assert "epic_runner.py start --plan-file" in SKILL_MD
    assert "epic_runner.py status --epic" in SKILL_MD


def test_binary_check_precedes_start() -> None:
    step4 = _step4()
    assert step4.index("CLAUDE_CODE_EXECPATH") < step4.index("epic_runner.py start")
    assert D1 in SKILL_MD


def test_launch_section_writes_plan_file_fields() -> None:
    step4 = _step4()
    for needle in ("epic-<epic>.plan.json", '"tickets"', "only when"):
        assert needle in step4, needle
    rm = step4.index("rm -f .context/epic-pickup/epic-<epic>.plan.json")
    assert rm < step4.index("with the Write tool")


def test_launch_section_handles_non_started_result() -> None:
    assert "no runner was started" in SKILL_MD


def test_launch_section_names_status_command() -> None:
    assert "status --epic <epic>" in SKILL_MD


def test_skill_md_at_least_150_lines_shorter_than_after_578() -> None:
    assert len(SKILL_MD.splitlines()) <= 189


def test_deleted_sections_are_gone() -> None:
    for heading in (
        "## Step 5",
        "## Step 6",
        "## Drift check against main",
        "### Link the stack",
    ):
        assert heading not in SKILL_MD, heading


def test_launch_section_watches_unless_detached() -> None:
    step4 = _step4()
    for needle in (
        "epic_runner.py watch --epic <epic>",
        "Monitor",
        "select:Monitor",
        "3600000",
        "run ended:",
        "--detach",
        "End the turn",
    ):
        assert needle in step4, needle
    assert "| `--detach` |" in SKILL_MD
