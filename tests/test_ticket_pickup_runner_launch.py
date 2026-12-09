import re
from pathlib import Path

from tests._ticket_pickup_text import RUNNER

SKILL_DIR = (
    Path(__file__).resolve().parent.parent
    / "ticket-pickup"
    / "skills"
    / "ticket-pickup"
)
SKILL = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
NO_CLI = (
    "Error: /ticket-pickup needs the Claude Code CLI to run Phases 3-6; none was"
    " found on PATH or in $CLAUDE_CODE_EXECPATH."
)
STARTED = (
    "Runner started for run <RUN_ID> (pid <pid>, claude <path> <version>). Log:"
    ' <log>. Progress: python3 "${CLAUDE_PLUGIN_ROOT}/scripts/pickup_runner.py"'
    " status --run-id <RUN_ID>"
)
QUOTED_SECTIONS = {
    "phase-3.md": ["Implementation"],
    "phase-6.md": ["Acceptance criteria check"],
    "phase-6b.md": [
        "Acceptance test persistence",
        "Sibling 2a",
        "Sibling 2b",
    ],
}


def _launch_section() -> str:
    return SKILL.split("## Launch the runner (Phases 3-6)")[1].split("\n## ")[0]


def _normalised(text: str) -> str:
    return " ".join(text.split())


def test_skill_launches_the_runner_after_phase_2() -> None:
    assert "## Launch the runner (Phases 3-6)" in SKILL
    assert 'pickup_runner.py" preflight' in SKILL
    assert 'pickup_runner.py" start --run-id' in SKILL
    assert 'pickup_runner.py" status --run-id' in SKILL
    assert "--base <ref>" in SKILL


def test_phase_2_success_goes_straight_to_the_launch() -> None:
    loop = _normalised(SKILL.split("## Phase-file loop")[1].split("\n## ")[0])
    assert "never this session" in loop
    assert "go straight to **Launch the runner**" in loop


def test_launch_section_is_gated_on_current_phase() -> None:
    section = _normalised(_launch_section())
    assert 'run_state.py" current-phase' in section
    assert "`phase3`, `phase4`, `phase5` or `phase6`" in section
    assert "`summary`" in section


def test_launch_section_prints_the_specified_lines() -> None:
    section = _normalised(_launch_section())
    assert NO_CLI in section
    assert STARTED in section


def test_launch_section_names_the_failure_paths() -> None:
    section = _normalised(_launch_section())
    assert "330000" in section
    assert "`ok`" in section
    assert "`halt_reason`" in section
    assert "no runner was started" in section
    assert "phase2: success" in section


def test_skill_drops_the_in_session_phase_handling() -> None:
    assert "resume directly at **Phase 5**" not in SKILL
    assert "Telemetry pattern" not in SKILL
    headings = [ln for ln in SKILL.splitlines() if ln.startswith("## ")]
    assert not [h for h in headings if h.startswith(("## Phase ", "## Terminal"))]


def test_runner_quoted_sections_are_phase_file_headings() -> None:
    for name, sections in QUOTED_SECTIONS.items():
        text = (SKILL_DIR / "phases" / name).read_text(encoding="utf-8")
        headings = re.findall(r"^#+ (.*)$", text, flags=re.MULTILINE)
        for section in sections:
            assert any(h.startswith(section) for h in headings), (name, section)


def test_phase_files_drop_the_orchestration_the_runner_owns() -> None:
    for name in ("phase-3.md", "phase-4.md", "phase-5.md", "phase-6.md", "phase-6b.md"):
        text = (SKILL_DIR / "phases" / name).read_text(encoding="utf-8")
        assert "update-phase" not in text, name
        assert "telemetry.py" not in text, name
        assert "Step 4" not in text, name
        assert "run_in_background: true" not in text, name


def test_phase_6_still_ends_with_its_phase_6b_line() -> None:
    text = (SKILL_DIR / "phases" / "phase-6.md").read_text(encoding="utf-8")
    last = text.rstrip("\n").splitlines()[-1]
    assert last == "Next, Read `phase-6b.md` in this same directory and follow it."


def test_runner_step_texts_name_existing_phase_6_sections() -> None:
    refs = re.findall(
        r'the "([^"]+)" (?:sub-agent task|section) (?:in|of) (phase-6b?\.md)', RUNNER
    )
    assert len(refs) == 3
    # The lookahead skips _prompt's bare filename argument.
    assert len(re.findall(r'phase-6b?\.md(?!")', RUNNER)) == len(refs)
    for section, name in refs:
        text = (SKILL_DIR / "phases" / name).read_text(encoding="utf-8")
        headings = re.findall(r"^#+ (.*)$", text, flags=re.MULTILINE)
        for sibling in ("2a", "2b"):
            wanted = section.replace("{name[-2:]}", sibling)
            assert any(h.startswith(wanted) for h in headings), (name, wanted)
