"""Acceptance tests for #853 (epic summary flags not-done criteria)."""

import json
from pathlib import Path
from types import SimpleNamespace

import epic_node
import epic_runner
import epic_state

FLAGGED = {
    "criterion": "posted on epic",
    "status": "Not met",
    "notes": "not done: no URL of the action recorded",
}


def _write(runs: Path, ticket: int, text: str, name: str = "000") -> None:
    d = runs / f"20260101T{name}Z-ticket-{ticket}-1" / "runner"
    d.mkdir(parents=True)
    (d / "acceptance-final.json").write_text(text)


def _summary(tmp_path: Path, runs: Path) -> str:
    def refuse(*_args: object, **_kwargs: object) -> str:
        raise RuntimeError("no shell")

    ctx = str(tmp_path / "ctx")
    epic_state.init(ctx, 1, [7])
    epic_state.mark_complete(ctx, 1, 7, "7-slug", "https://github.com/o/r/pull/7")
    state = epic_state.load(ctx, 1)
    deps = SimpleNamespace(run_shell=refuse, drift_run=refuse, runs_dir=str(runs))
    plan = {"epic": 1, "order": [7]}
    return epic_runner._summary_text(plan, state, deps, "", False)


def test_ac1_not_done_returns_only_flagged_rows(tmp_path):
    ok = {"criterion": "ok", "status": "Met", "notes": ""}
    _write(tmp_path, 7, json.dumps({"rows": [FLAGGED, ok]}))
    assert epic_node.not_done(str(tmp_path), 7) == ["posted on epic"]


def test_ac1_not_done_empty_without_data(tmp_path):
    assert epic_node.not_done(str(tmp_path), 7) == []
    _write(tmp_path, 7, "{not json")
    assert epic_node.not_done(str(tmp_path), 7) == []


def test_ac2_summary_lists_flagged_criteria(tmp_path):
    runs = tmp_path / "runs"
    _write(runs, 7, json.dumps({"rows": [FLAGGED]}))
    text = _summary(tmp_path, runs)
    assert "Not done:" in text
    assert "- #7: posted on epic" in text


def test_ac2_summary_omits_section_when_nothing_flagged(tmp_path):
    runs = tmp_path / "runs"
    _write(runs, 7, json.dumps({"rows": []}))
    assert "Not done:" not in _summary(tmp_path, runs)
