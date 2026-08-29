"""Versioned run-state contract for /ticket-pickup: one run.json per run
directory recording source, ticket/epic, base SHA, per-phase status, and
artifact hashes. Like telemetry.py, this schema stores only identifiers and
hashes — never file content — so it never becomes a place credentials or raw
ticket/PR text can leak."""

import hashlib
import json
import os
import pathlib
from typing import Any

SCHEMA_VERSION = 1
_RUN_JSON_FILENAME = "run.json"
_VALID_PHASE_STATUSES = {"success", "failure", "started"}


def _run_json_path(run_dir: str) -> pathlib.Path:
    return pathlib.Path(run_dir) / _RUN_JSON_FILENAME


def _read_run(run_dir: str) -> dict[str, Any]:
    return json.loads(_run_json_path(run_dir).read_text())


def _write_run(run_dir: str, record: dict[str, Any]) -> None:
    """Write run.json atomically: a crash mid-write must never leave a
    truncated/corrupt file, since that would silently disable run-state
    tracking for the rest of the run (JSONDecodeError on the next read) and
    lose resumability for exactly the crash scenario resumability exists to
    handle. Write to a sibling temp file, then os.replace() onto the real
    path — os.replace is atomic on both POSIX and Windows."""
    path = pathlib.Path(run_dir)
    path.mkdir(parents=True, exist_ok=True)
    final_path = path / _RUN_JSON_FILENAME
    tmp_path = path / f"{_RUN_JSON_FILENAME}.tmp"
    tmp_path.write_text(json.dumps(record))
    os.replace(tmp_path, final_path)


def init_run(
    run_dir: str,
    source: str,
    ticket: int,
    epic: int | None,
    base_sha: str,
) -> dict[str, Any]:
    """Write a fresh run.json. Only called once per run directory — RUN_ID
    already embeds a timestamp + PID, so a fresh run never collides with an
    existing one; callers resuming a prior run use update_phase /
    record_artifact_hash instead of calling this again."""
    record: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "source": source,
        "ticket": ticket,
        "epic": epic,
        "base_sha": base_sha,
        "phase_state": {},
        "artifact_hashes": {},
    }
    _write_run(run_dir, record)
    return record
