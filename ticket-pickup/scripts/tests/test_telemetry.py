import json
import pathlib

from telemetry import record_call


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
