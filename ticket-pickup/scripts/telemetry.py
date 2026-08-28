import json
import pathlib
from typing import Any

_METRICS_FILENAME = "metrics.jsonl"
_VALID_STATUSES = {"success", "failure", "timeout"}


def record_call(
    run_dir: str,
    phase: str,
    purpose: str,
    model: str,
    elapsed_s: float,
    prompt_bytes: int,
    output_bytes: int,
    status: str,
) -> dict[str, Any]:
    """Append one sub-agent call record as a JSON line under run_dir/metrics.jsonl.

    Callers pass only byte counts, never prompt/output text — this is what
    keeps credentials, raw ticket/PR content, and full prompts structurally
    out of the metrics file (see output-schema note in the module docstring)."""
    if status not in _VALID_STATUSES:
        raise ValueError(
            f"status must be one of {sorted(_VALID_STATUSES)}, got {status!r}"
        )
    record: dict[str, Any] = {
        "phase": phase,
        "purpose": purpose,
        "model": model,
        "elapsed_s": elapsed_s,
        "prompt_bytes": prompt_bytes,
        "output_bytes": output_bytes,
        "status": status,
    }
    path = pathlib.Path(run_dir)
    path.mkdir(parents=True, exist_ok=True)
    with (path / _METRICS_FILENAME).open("a") as f:
        f.write(json.dumps(record) + "\n")
    return record
