"""Content guard for the emit_metrics.py wiring in adversarial-review (issue #774)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "adversarial-review"
TERMINAL = ROOT / "references" / "controller-terminal.md"
SKILL = ROOT / "skills" / "review-loop-controller" / "SKILL.md"


def _section(path: Path, heading: str) -> str:
    text = path.read_text(encoding="utf-8")
    return text.split(heading, 1)[1].split("\n## ", 1)[0]


def _emit() -> str:
    return _section(TERMINAL, "\n## Emit run metrics (durable log)")


def test_emit_section_runs_the_script_not_inline_python() -> None:
    assert re.search(r"python3 \S*scripts/emit_metrics\.py", _emit())
    assert "from run_metrics import" not in TERMINAL.read_text(encoding="utf-8")


def test_emit_command_is_flat() -> None:
    line = next(ln for ln in _emit().splitlines() if "scripts/emit_metrics.py" in ln)
    assert not any(token in line for token in ("<<", "{", '"', "'"))


def test_session_object_travels_in_a_file() -> None:
    assert ".adversarial-review/session.json" in _emit()


def test_record_is_not_best_effort() -> None:
    emit = _emit()
    assert "best-effort" not in emit
    assert "not complete" in emit


def test_emit_failure_aborts_without_retrying_the_script() -> None:
    emit = _emit()
    assert "abort_record.py" in emit
    assert "never run `emit_metrics.py` again" in emit


def test_skill_pointer_says_run_is_not_complete() -> None:
    assert "not complete" in _section(SKILL, "\n## Emit run metrics (durable log)")


def test_emit_and_abort_commands_pass_no_root() -> None:
    text = TERMINAL.read_text(encoding="utf-8")
    assert not re.search(r"scripts/(?:emit_metrics|abort_record)\.py[^`]*--root", text)
    assert "<repo_root>" not in text


def test_publishing_resolves_before_session_json_is_written() -> None:
    emit = _emit()
    assert "gh pr view" in emit
    assert "before writing" in emit
    assert emit.index("gh pr view") < emit.index("Write tool")


def test_session_json_is_edited_only_with_write_tool() -> None:
    emit = _emit()
    assert "Change `session.json` only with the Write tool" in emit
    assert "never edit `session.json` with `sed`" in emit


def test_emit_script_runs_alone() -> None:
    emit = _emit()
    assert "as its own Bash command" in emit
    assert "never chained with `&&` or `;`" in emit


def test_script_failed_means_only_emit_metrics_exit_2() -> None:
    aborts = _section(TERMINAL, "\n## Mid-run aborts")
    line = next(ln for ln in aborts.splitlines() if "`script-failed`" in ln)
    assert "exit 2" in line and "`emit_metrics:`" in line
    assert "another script" not in line
    emit = _emit().lower()
    assert "exit 2" in emit and "any other exit code" in emit
