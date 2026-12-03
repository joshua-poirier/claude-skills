"""Acceptance tests for #555: telemetry start/end and fail-soft state writes."""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parent.parent / "ticket-pickup" / "scripts")
)

import run_state  # noqa: E402
import telemetry  # noqa: E402


def _run(main, argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, dict]:
    rc = main(argv)
    return rc, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _records(run_dir: pathlib.Path) -> list[dict]:
    return [json.loads(x) for x in (run_dir / "metrics.jsonl").read_text().splitlines()]


def test_start_then_end_record_is_timed_and_matches_record_call_keys(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # "runs `start` then `end` and asserts the `metrics.jsonl` record has
    # `elapsed_s >= 0`,
    # `started_at`, `ended_at`, and the same keys `record-call` writes"
    timed, ref = tmp_path / "timed", tmp_path / "ref"
    assert (
        _run(
            telemetry.main,
            [
                "start",
                "--run-dir",
                str(timed),
                "--phase",
                "p1",
                "--purpose",
                "x",
                "--model",
                "haiku",
            ],
            capsys,
        )[0]
        == 0
    )
    assert (
        _run(
            telemetry.main,
            ["end", "--run-dir", str(timed), "--purpose", "x", "--status", "success"],
            capsys,
        )[0]
        == 0
    )
    _run(
        telemetry.main,
        [
            "record-call",
            "--run-dir",
            str(ref),
            "--phase",
            "p1",
            "--purpose",
            "x",
            "--model",
            "haiku",
            "--elapsed-s",
            "1",
            "--prompt-bytes",
            "0",
            "--output-bytes",
            "0",
            "--status",
            "success",
        ],
        capsys,
    )
    (rec,) = _records(timed)
    assert rec["elapsed_s"] >= 0
    assert rec["started_at"] and rec["ended_at"]
    assert set(_records(ref)[0]) <= set(rec)


def test_end_without_start_is_soft_and_counted_untimed(
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # "`end` without a prior `start` exits 0 and the record is counted in
    # `summarize`'s `untimed_calls`"
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sid")
    projects = tmp_path / "projects"
    (projects / "-w").mkdir(parents=True)
    (projects / "-w" / "sid.jsonl").write_text(
        json.dumps(
            {
                "type": "assistant",
                "timestamp": "2026-01-01T00:00:01.000Z",
                "message": {"id": "a", "usage": {"input_tokens": 1}},
            }
        )
    )
    run = tmp_path / "run"
    rc, _ = _run(
        telemetry.main,
        ["end", "--run-dir", str(run), "--purpose", "x", "--status", "success"],
        capsys,
    )
    assert rc == 0
    assert (
        telemetry.tokens(str(run), projects_dir=str(projects), cwd="/w")[
            "untimed_calls"
        ]
        == 1
    )


def test_start_with_path_traversal_purpose_warns_and_writes_nothing_outside(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # "`start --purpose '../x'` exits 0 with `"status": "warning"` and writes
    # no file outside the run dir"
    run = tmp_path / "sub" / "run"
    rc, out = _run(
        telemetry.main,
        [
            "start",
            "--run-dir",
            str(run),
            "--phase",
            "p",
            "--purpose",
            "../x",
            "--model",
            "m",
        ],
        capsys,
    )
    assert rc == 0
    assert out["status"] == "warning"
    outside = [p for p in tmp_path.rglob("*") if p.is_file() and run not in p.parents]
    assert outside == []


def test_update_phase_on_missing_run_dir_warns_and_exits_zero(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # "`update-phase` against a non-existent run dir exits 0 and prints
    # `"status": "warning"`"
    rc, out = _run(
        run_state.main,
        [
            "update-phase",
            "--run-dir",
            str(tmp_path / "missing"),
            "--phase",
            "p1",
            "--status",
            "done",
        ],
        capsys,
    )
    assert rc == 0
    assert out["status"] == "warning"
