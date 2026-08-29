import hashlib
import json
import pathlib

import pytest

from run_state import SCHEMA_VERSION, init_run, record_artifact_hash, update_phase


def test_init_run_writes_run_json_with_all_required_fields(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    record = init_run(
        run_dir=str(run_dir),
        source="ticket-pickup",
        ticket=429,
        epic=427,
        base_sha="abc123",
    )
    assert record == {
        "schema_version": SCHEMA_VERSION,
        "source": "ticket-pickup",
        "ticket": 429,
        "epic": 427,
        "base_sha": "abc123",
        "phase_state": {},
        "artifact_hashes": {},
    }
    on_disk = json.loads((run_dir / "run.json").read_text())
    assert on_disk == record


def test_init_run_epic_defaults_to_none(tmp_path: pathlib.Path) -> None:
    record = init_run(str(tmp_path / "run"), "ticket-pickup", 429, None, "abc123")
    assert record["epic"] is None


def test_init_run_creates_run_dir_if_missing(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "nested" / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    assert (run_dir / "run.json").exists()


def test_update_phase_sets_status(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    record = update_phase(str(run_dir), "phase1", "success")
    assert record["phase_state"] == {"phase1": "success"}


def test_update_phase_accumulates_across_calls(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    update_phase(str(run_dir), "phase1", "success")
    record = update_phase(str(run_dir), "phase2", "failure")
    assert record["phase_state"] == {"phase1": "success", "phase2": "failure"}


def test_update_phase_overwrites_same_phase(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    update_phase(str(run_dir), "phase5", "failure")
    record = update_phase(str(run_dir), "phase5", "success")
    assert record["phase_state"] == {"phase5": "success"}


def test_update_phase_rejects_invalid_status(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    with pytest.raises(ValueError, match="status"):
        update_phase(str(run_dir), "phase1", "bogus")


def test_record_artifact_hash_stores_sha256_of_file_contents(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    artifact = tmp_path / "ticket.md"
    artifact.write_text("hello")
    record = record_artifact_hash(str(run_dir), "ticket.md", str(artifact))
    assert record["artifact_hashes"]["ticket.md"] == hashlib.sha256(b"hello").hexdigest()


def test_record_artifact_hash_accumulates_multiple_names(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    a = tmp_path / "ticket.md"
    a.write_text("a")
    b = tmp_path / "implementation-plan.md"
    b.write_text("b")
    record_artifact_hash(str(run_dir), "ticket.md", str(a))
    record = record_artifact_hash(str(run_dir), "implementation-plan.md", str(b))
    assert set(record["artifact_hashes"]) == {"ticket.md", "implementation-plan.md"}


def test_record_artifact_hash_missing_file_raises(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    with pytest.raises(FileNotFoundError):
        record_artifact_hash(str(run_dir), "ticket.md", str(tmp_path / "missing.md"))
