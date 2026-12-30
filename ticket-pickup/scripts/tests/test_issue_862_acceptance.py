import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pickup_runner
import pytest
import run_state

EXCLUDES = (
    ":(exclude)adversarial-review-log",
    ":(exclude)adversarial-plan-review-log",
    ":(exclude)uv.lock",
)


def _ctx(tmp_path: Path, estimate: int | None, numstat: str, rc: int = 0) -> Any:
    if estimate is not None:
        apr = tmp_path / ".adversarial-plan-review"
        apr.mkdir()
        (apr / "gate.json").write_text(json.dumps({"estimated_loc_total": estimate}))
    calls: list[list[str]] = []

    def run_shell(cmd: list[str]) -> Any:
        calls.append(cmd)
        return SimpleNamespace(returncode=rc, stdout=numstat)

    return SimpleNamespace(
        cwd=tmp_path, run_dir=tmp_path / "run", run_shell=run_shell, calls=calls
    )


def _record(
    monkeypatch: pytest.MonkeyPatch, ctx: Any, base: str = "origin/main"
) -> dict[str, str]:
    notes: dict[str, str] = {}
    monkeypatch.setattr(
        pickup_runner, "_note", lambda _c, k, v: notes.__setitem__(k, v)
    )
    pickup_runner._record_size(ctx, base)  # pyright: ignore[reportPrivateUsage]
    return notes


def test_ac1_note_keys_accept_size_keys() -> None:
    assert {"plan_estimate_loc", "final_diff_loc", "size_over"} <= run_state.NOTE_KEYS


@pytest.mark.parametrize(("added", "over"), [(250, "true"), (200, "false")])
def test_ac3_size_notes_flag_only_strictly_over_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, added: int, over: str
) -> None:
    ctx = _ctx(tmp_path, 100, f"{added}\t0\tf.py\n")
    assert _record(monkeypatch, ctx) == {
        "plan_estimate_loc": "100",
        "final_diff_loc": str(added),
        "size_over": over,
    }


def test_ac3_numstat_excludes_review_logs_and_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _ctx(tmp_path, 100, "1\t0\tf.py\n")
    _record(monkeypatch, ctx)
    [cmd] = ctx.calls
    assert "origin/main...HEAD" in cmd
    assert set(EXCLUDES) <= set(cmd)


@pytest.mark.parametrize("case", ["no-estimate", "diff-fails"])
def test_ac3_size_skipped_without_estimate_or_diff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    ctx = (
        _ctx(tmp_path, None, "")
        if case == "no-estimate"
        else _ctx(tmp_path, 100, "", rc=1)
    )
    assert _record(monkeypatch, ctx) == {"size_over": "skipped"}


def _render(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, notes: dict) -> str:
    (tmp_path / "runner").mkdir(exist_ok=True)
    monkeypatch.setattr(pickup_runner, "_read", lambda _d: {"notes": notes})
    ctx: Any = SimpleNamespace(run_dir=tmp_path, inputs={"ticket": 1})
    final = {"rows": [], "overall": "ok"}
    pickup_runner._render_report(ctx, final, 0, 0)  # pyright: ignore[reportPrivateUsage]
    return (tmp_path / "acceptance-report.md").read_text()


def test_ac4_size_line_precedes_overall_when_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    notes = {
        "size_over": "true",
        "plan_estimate_loc": "100",
        "final_diff_loc": "250",
    }
    report = _render(tmp_path, monkeypatch, notes)
    size = "**Size:** +250 LOC vs plan estimate 100"
    assert size in report
    assert report.index(size) < report.index("**Overall:**")


@pytest.mark.parametrize("flag", ["false", "skipped"])
def test_ac4_no_size_line_unless_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flag: str
) -> None:
    notes = {"size_over": flag, "plan_estimate_loc": "100", "final_diff_loc": "250"}
    assert "**Size:**" not in _render(tmp_path, monkeypatch, notes)
