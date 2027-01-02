"""Acceptance criteria for ticket #937."""

from pathlib import Path

_PLUGIN = Path(__file__).resolve().parents[2]
_SKILL_DIR = _PLUGIN / "skills" / "ticket-pickup"
_SKILL = (_SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
_PHASE1 = (_SKILL_DIR / "phases" / "phase-1.md").read_text(encoding="utf-8")
_SCRIPTS_README = (_PLUGIN / "scripts" / "README.md").read_text(encoding="utf-8")
_ROOT_README = (_PLUGIN.parent / "README.md").read_text(encoding="utf-8")


def _line(text: str, start: str) -> str:
    return next(line for line in text.splitlines() if line.startswith(start))


def test_c1_frontmatter_and_run_variables() -> None:
    assert "--source github|jira" in _line(_SKILL, "description:")
    assert "`source`" in _line(_SKILL, "**Run variables:**")


def test_c2_argument_table() -> None:
    row = _line(_SKILL, "| `--source <github\\|jira>`")
    for token in ("`github`", "JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN"):
        assert token in row
    assert "Jira key" in _line(_SKILL, "| `--ticket ")
    # the --epic row defers to the --ticket row
    assert "Same" in _line(_SKILL, "| `--epic ")


def test_c3_no_ticket_prompt() -> None:
    assert "Jira key" in _line(_SKILL, "No ticket provided.")


def test_c4_per_source_validation_errors() -> None:
    assert "looks like a Jira key. Pass --source jira" in _SKILL
    assert "with --source jira the ticket must be a Jira key" in _SKILL


def test_c5_ticket_source_passed_to_run_state() -> None:
    for command in ("find-resumable", "init"):
        start = _SKILL.index(f'run_state.py" {command}')
        block = _SKILL[start : _SKILL.index("```", start)]
        assert "--ticket-source <source>" in block


def test_c6_init_validates_epic_per_source() -> None:
    assert "validates `--epic` as a ticket id for the source" in _SKILL


def test_c7_phase1_passes_source() -> None:
    assert "--source <source>" in _line(_PHASE1, 'python3 "${CLAUDE_PLUGIN_ROOT}')


def test_c8_phase1_abort_prints_error() -> None:
    start = _PHASE1.index("Error: Phase 1 failed")
    assert "<error>" in _PHASE1[start : _PHASE1.index("```", start)]


def test_c9_phase1_skips_claim_under_jira() -> None:
    line = _line(_PHASE1, "Under `--source jira`")
    assert "do not run `ticket_claim.py`" in line
    assert "`warning` note" in line
    assert "ticket claim skipped: not supported for Jira yet" in line


def test_c10_runner_row_documents_source() -> None:
    assert "--source github\\|jira" in _line(_SCRIPTS_README, "| `pickup_runner.py`")


def test_c11_stale_runner_sentence_removed() -> None:
    assert "does not pass `--source`" not in _SCRIPTS_README


def test_c12_run_state_row_documents_ticket_source() -> None:
    row = _line(_SCRIPTS_README, "| `run_state.py`")
    assert "--ticket-source" in row
    assert "`ticket_source`" in row


def test_c13_root_readme_flags() -> None:
    line = next(
        line
        for line in _ROOT_README.splitlines()
        if line.startswith("Flags:") and "--source jira" in line
    )
    for feature in ("claiming", "archiving the plan", "auto-decompose"):
        assert feature in line
