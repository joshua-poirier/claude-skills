import json
import pathlib

from run_state import SCHEMA_VERSION, init_run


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
