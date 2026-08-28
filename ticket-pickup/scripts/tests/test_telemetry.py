import json
import pathlib
import subprocess
import sys

from telemetry import record_call, summarize

_ARTIFACT_FILENAMES = ("ticket.md", "implementation-plan.md", "self-improvement.md")


def test_record_call_writes_one_jsonl_line(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    record = record_call(
        run_dir=str(run_dir),
        phase="phase1",
        purpose="ticket-read",
        model="haiku",
        elapsed_s=1.5,
        prompt_bytes=200,
        output_bytes=50,
        status="success",
    )
    assert record == {
        "phase": "phase1",
        "purpose": "ticket-read",
        "model": "haiku",
        "elapsed_s": 1.5,
        "prompt_bytes": 200,
        "output_bytes": 50,
        "status": "success",
    }
    lines = (run_dir / "metrics.jsonl").read_text().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == record


def test_record_call_appends_across_calls(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    record_call(str(run_dir), "phase1", "ticket-read", "haiku", 1.0, 10, 10, "success")
    record_call(str(run_dir), "phase3", "archive", "haiku", 2.0, 20, 20, "success")
    lines = (run_dir / "metrics.jsonl").read_text().splitlines()
    assert len(lines) == 2


def test_record_call_creates_run_dir_if_missing(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "nested" / "run"
    record_call(str(run_dir), "phase1", "ticket-read", "haiku", 1.0, 10, 10, "success")
    assert (run_dir / "metrics.jsonl").exists()


def test_record_call_rejects_invalid_status(tmp_path: pathlib.Path) -> None:
    import pytest

    with pytest.raises(ValueError, match="status"):
        record_call(str(tmp_path / "run"), "phase1", "x", "haiku", 1.0, 1, 1, "bogus")


def test_record_call_schema_has_no_content_fields(tmp_path: pathlib.Path) -> None:
    """Locks the schema to identifiers/byte-counts only — the redaction
    requirement (no credentials/prompt/PR content in the metrics file) is
    satisfied by never having a text-content field to leak into, not by a
    redaction pass. A future field addition must update this test."""
    record = record_call(
        str(tmp_path / "run"), "phase1", "ticket-read", "haiku", 1.0, 10, 10, "success"
    )
    assert set(record.keys()) == {
        "phase",
        "purpose",
        "model",
        "elapsed_s",
        "prompt_bytes",
        "output_bytes",
        "status",
    }


def test_summarize_counts_calls_and_sums_artifact_sizes_on_disk(
    tmp_path: pathlib.Path,
) -> None:
    run_dir = tmp_path / "run"
    context_dir = tmp_path / "context"
    context_dir.mkdir()
    record_call(str(run_dir), "phase1", "ticket-read", "haiku", 1.0, 10, 10, "success")
    record_call(str(run_dir), "phase3", "archive", "haiku", 2.0, 20, 20, "failure")
    (context_dir / "ticket.md").write_text("x" * 100)
    assert summarize(str(run_dir), str(context_dir)) == {
        "call_count": 2,
        "failure_count": 1,
        "working_set_bytes": 100,
    }


def test_summarize_missing_run_dir_and_context_dir_returns_zeroes(
    tmp_path: pathlib.Path,
) -> None:
    """The missing/failed-call case: a run that never recorded anything (e.g.
    telemetry was unavailable for the whole run) must not raise — the
    terminal summary always has a number to print."""
    assert summarize(
        str(tmp_path / "never-created"), str(tmp_path / "never-created-ctx")
    ) == {
        "call_count": 0,
        "failure_count": 0,
        "working_set_bytes": 0,
    }


def test_summarize_ignores_blank_lines_in_metrics_file(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True)
    (run_dir / "metrics.jsonl").write_text(
        json.dumps({"status": "success"})
        + "\n\n"
        + json.dumps({"status": "failure"})
        + "\n"
    )
    result = summarize(str(run_dir), str(tmp_path / "no-context"))
    assert result["call_count"] == 2
    assert result["failure_count"] == 1


def test_summarize_skips_corrupted_line_but_still_counts_the_call(
    tmp_path: pathlib.Path,
) -> None:
    """A run killed/crashed mid-write leaves a truncated trailing JSON line.
    That line was clearly an attempted call (it must count toward
    call_count) but its status is unreadable, so it must not count toward
    failure_count, and it must never raise."""
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True)
    (run_dir / "metrics.jsonl").write_text(
        json.dumps({"status": "failure"}) + "\n" + '{"status": "fail'
    )
    result = summarize(str(run_dir), str(tmp_path / "no-context"))
    assert result["call_count"] == 2
    assert result["failure_count"] == 1


def test_summarize_ignores_artifact_files_that_do_not_exist(
    tmp_path: pathlib.Path,
) -> None:
    context_dir = tmp_path / "context"
    context_dir.mkdir()
    (context_dir / "ticket.md").write_text("abc")
    assert (
        summarize(str(tmp_path / "never-created"), str(context_dir))[
            "working_set_bytes"
        ]
        == 3
    )


def _run_cli(
    tmp_path: pathlib.Path, args: list[str]
) -> subprocess.CompletedProcess[str]:
    script = pathlib.Path(__file__).parent.parent / "telemetry.py"
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )


def test_cli_record_call_exits_0_and_prints_record(tmp_path: pathlib.Path) -> None:
    result = _run_cli(
        tmp_path,
        [
            "record-call",
            "--run-dir",
            "run",
            "--phase",
            "phase1",
            "--purpose",
            "ticket-read",
            "--model",
            "haiku",
            "--elapsed-s",
            "1.5",
            "--prompt-bytes",
            "10",
            "--output-bytes",
            "20",
            "--status",
            "success",
        ],
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["status"] == "success"


def test_cli_record_call_invalid_status_fails_soft(tmp_path: pathlib.Path) -> None:
    result = _run_cli(
        tmp_path,
        [
            "record-call",
            "--run-dir",
            "run",
            "--phase",
            "phase1",
            "--purpose",
            "x",
            "--model",
            "haiku",
            "--elapsed-s",
            "1.0",
            "--prompt-bytes",
            "1",
            "--output-bytes",
            "1",
            "--status",
            "bogus",
        ],
    )
    assert result.returncode != 0
    outcome = json.loads(result.stdout)
    assert outcome["status"] == "failed"
    assert "error" in outcome


def test_cli_summarize_on_missing_run_dir(tmp_path: pathlib.Path) -> None:
    result = _run_cli(tmp_path, ["summarize", "--run-dir", "never-created"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout) == {
        "call_count": 0,
        "failure_count": 0,
        "working_set_bytes": 0,
    }
