from pathlib import Path
from typing import Any

import pytest
import web_check


def _gate_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: str
) -> dict[str, Any]:
    monkeypatch.chdir(tmp_path)
    skill = tmp_path / ".claude/skills/web-check/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("x")

    def shell(cmd: list[str]) -> str:
        return "" if cmd[0] == "gh" else files

    return dict(web_check.gate(1, "o/r", "origin/main", run_shell=shell))


def test_ac1_test_only_frontend_diff_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = _gate_for(
        tmp_path, monkeypatch, "frontend/apps/web/src/pages/Chat.test.tsx\0"
    )
    assert out["run"] is False
    assert out["reason"]


def _record(tmp_path: Path, text: str) -> dict[str, Any]:
    table = tmp_path / "table.md"
    table.write_text(text)
    return dict(web_check.record(str(table)))


def test_ac2_skip_line_is_a_skip_not_a_failure(tmp_path: Path) -> None:
    out = _record(tmp_path, "SKIP: no UI source changed\n")
    assert out["token"] == "SKIP"
    assert out["reason"] == "no UI source changed"
