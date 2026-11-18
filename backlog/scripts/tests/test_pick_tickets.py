from __future__ import annotations

import json
import subprocess  # nosec B404
from typing import Any

import pick_tickets
import pytest


def test_prints_picks_and_forwards_args(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, Any] = {}

    def fake_select(repo: str, skipped: set[int], count: int, filters: list[str]):
        seen.update(repo=repo, skipped=skipped, count=count, filters=filters)
        return [7, 3]

    def fake_run(args: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 0, stdout="o/r\n")

    monkeypatch.setattr(pick_tickets.subprocess, "run", fake_run)
    monkeypatch.setattr(pick_tickets, "select_ready", fake_select)
    argv = ["--count", "2", "--search", 'label:"priority: high"', "--skip", "4,5"]
    assert pick_tickets.main(argv) == 0
    assert json.loads(capsys.readouterr().out) == [7, 3]
    assert seen == {
        "repo": "o/r",
        "skipped": {4, 5},
        "count": 2,
        "filters": ["--search", 'label:"priority: high"'],
    }


@pytest.mark.parametrize("argv", [["--count", "0"], ["--count", "1", "--skip", "a"]])
def test_rejects_bad_args(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        pick_tickets.main(argv)
