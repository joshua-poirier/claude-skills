import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pickup_runner
import pytest
from pickup_runner import Halt


def _run_lint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, gate: Any
) -> tuple[Any, list[tuple[str, str]], list[list[str]]]:
    notes: list[tuple[str, str]] = []
    calls: list[list[str]] = []

    def run_shell(argv: list[str], **_: Any) -> Any:
        calls.append(argv)
        out = gate if isinstance(gate, str) else json.dumps(gate)
        return SimpleNamespace(stdout=out, returncode=0)

    monkeypatch.setattr(
        pickup_runner, "_note", lambda _ctx, key, value: notes.append((key, value))
    )
    ctx = SimpleNamespace(
        run_dir=tmp_path,
        cwd=tmp_path,
        inputs={"pr_base": "origin/main"},
        caps={"other": 1},
        run_shell=run_shell,
    )
    try:
        result: Any = pickup_runner._lint(ctx)  # pyright: ignore[reportArgumentType]
    except Halt as halt:
        result = halt
    return result, notes, calls


def test_ac1_new_errors_halt_with_capped_hint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    new = [f"f.py: e{i}" for i in range(25)]
    gate = {"status": "new-errors", "new": new, "preexisting": 4}
    result, _, calls = _run_lint(monkeypatch, tmp_path, gate)
    assert isinstance(result, Halt)
    assert result.reason == "lint-failed"
    hint = result.hint or ""
    assert "e19" in hint and "e20" not in hint
    assert "4 pre-existing" in hint
    assert "resume" in hint
    assert calls[0][-2:] == ["--base", "origin/main"]


def test_ac2_ok_and_skipped_statuses(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ok, _, _ = _run_lint(monkeypatch, tmp_path, {"status": "ok", "preexisting": 0})
    assert ok == "ok"
    skipped = {"status": "skipped", "reason": "no lint target"}
    result, _, _ = _run_lint(monkeypatch, tmp_path, skipped)
    assert result == "skipped: no lint target"


def test_ac2_ok_with_preexisting_records_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result, notes, _ = _run_lint(
        monkeypatch, tmp_path, {"status": "ok", "new": [], "preexisting": 2}
    )
    assert result == "ok"
    assert [k for k, _ in notes] == ["warning"]


@pytest.mark.parametrize(
    "gate",
    [
        "not json",
        {"status": "unavailable", "reason": "timed out"},
        {"status": "new-errors", "new": [], "preexisting": 0},
    ],
)
def test_ac2_unavailable_warns(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, gate: Any
) -> None:
    result, notes, _ = _run_lint(monkeypatch, tmp_path, gate)
    assert result == "warning: unavailable"
    assert [k for k, _ in notes] == ["warning"]
