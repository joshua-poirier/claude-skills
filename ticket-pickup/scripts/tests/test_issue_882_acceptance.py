from pathlib import Path

import pytest
from web_check import gate


def _repo(tmp_path: Path, ticket: str) -> None:
    (tmp_path / ".context").mkdir()
    (tmp_path / ".context" / "ticket.md").write_text(ticket, encoding="utf-8")
    skill = tmp_path / ".claude" / "skills" / "web-check"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("skill", encoding="utf-8")


def _shell(cmd: list[str]) -> str:
    return "" if "issue" in cmd else "README.md\0"


@pytest.mark.parametrize(
    "ticket",
    ["Please run /web-check on this.", "Do a headless browser check."],
)
def test_ac4_ticket_naming_check_runs_despite_non_ui_diff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ticket: str
) -> None:
    """AC4: a named web check is not skipped from the diff alone."""
    _repo(tmp_path, ticket)
    monkeypatch.chdir(tmp_path)
    result = gate(1, "o/r", "main", run_shell=_shell)
    assert result["run"] is True


def test_ac4_unnamed_check_still_skipped_for_non_ui_diff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC4: without a mention, a non-UI diff skips the check."""
    _repo(tmp_path, "Fix a typo in the docs.")
    monkeypatch.chdir(tmp_path)
    result = gate(1, "o/r", "main", run_shell=_shell)
    assert result["run"] is False


def test_ac4_skip_flag_wins_over_ticket_mention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC4: --skip-web-check overrides a ticket mention."""
    _repo(tmp_path, "Please run /web-check.")
    monkeypatch.chdir(tmp_path)
    result = gate(1, "o/r", "main", skip=True, run_shell=_shell)
    assert result["run"] is False


def test_ac4_needs_desktop_check_label_wins_over_ticket_mention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC4: the needs-desktop-check label overrides a ticket mention."""
    _repo(tmp_path, "Please run /web-check.")
    monkeypatch.chdir(tmp_path)

    def shell(cmd: list[str]) -> str:
        return "needs-desktop-check\n" if "issue" in cmd else ""

    assert gate(1, "o/r", "main", run_shell=shell)["run"] is False


def test_ac4_negated_mention_does_not_force_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC4: a negated mention is ignored."""
    _repo(tmp_path, "Do not run /web-check here.")
    monkeypatch.chdir(tmp_path)
    assert gate(1, "o/r", "main", run_shell=_shell)["run"] is False
