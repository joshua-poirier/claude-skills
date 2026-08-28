"""Run-cost telemetry for /ticket-pickup: records per-sub-agent-call metrics
and reports run totals. The schema stores only identifiers and byte counts,
never prompt/output text, so credentials and raw ticket/PR content cannot
appear in the metrics file."""

import json
import pathlib
from typing import Any

_METRICS_FILENAME = "metrics.jsonl"
_VALID_STATUSES = {"success", "failure", "timeout"}
_ARTIFACT_FILENAMES = ("ticket.md", "implementation-plan.md", "self-improvement.md")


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


def summarize(run_dir: str, context_dir: str = ".context") -> dict[str, Any]:
    """Read back metrics.jsonl for the call/failure counts and sum the known
    artifact filenames' *current* on-disk sizes under context_dir for the
    working-set total — there is no persisted artifact-size snapshot to read
    back. Never raises on a missing run dir, missing metrics file, or
    missing artifact files — an instrumentation-free run still needs a
    summary to print."""
    path = pathlib.Path(run_dir)
    metrics_path = path / _METRICS_FILENAME
    call_count = 0
    failure_count = 0
    if metrics_path.exists():
        for line in metrics_path.read_text().splitlines():
            if not line.strip():
                continue
            call_count += 1
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if record.get("status") == "failure":
                failure_count += 1
    context_path = pathlib.Path(context_dir)
    working_set_bytes = sum(
        (context_path / name).stat().st_size
        for name in _ARTIFACT_FILENAMES
        if (context_path / name).exists()
    )
    return {
        "call_count": call_count,
        "failure_count": failure_count,
        "working_set_bytes": working_set_bytes,
    }
