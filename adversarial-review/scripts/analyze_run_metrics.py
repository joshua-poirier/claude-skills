"""Read-side aggregation of SI-0 run-metrics logs into a baseline report (SI-1)."""

from __future__ import annotations

import json
import pathlib
import statistics
import sys
from typing import Any

from run_metrics import validate_record

_LOG_DIR_NAMES = {
    "adversarial-review": "adversarial-review-log",
    "adversarial-plan-review": "adversarial-plan-review-log",
}


def discover_records(
    roots: list[str],
) -> tuple[dict[str, dict[str, dict[str, Any]]], list[str]]:
    """Load run-metrics records from every <root>/<plugin>-log/*.json.

    Dedupes by run_id within each plugin across all roots, keeping the first
    occurrence (roots are scanned in the order given). Malformed files
    (including valid-JSON-but-non-object files), files whose plugin field
    doesn't match the directory they were found in, and same-run_id records
    whose content diverges across roots (ignoring `ts`, since two otherwise-
    identical records legitimately get different write timestamps) are all
    skipped/resolved-by-first-seen with a warning — printed to stderr and
    also returned, so callers can surface data-quality issues in a generated
    report rather than only in the terminal.
    """
    by_plugin: dict[str, dict[str, dict[str, Any]]] = {
        plugin: {} for plugin in _LOG_DIR_NAMES
    }
    warnings: list[str] = []

    def _warn(message: str) -> None:
        print(f"warning: {message}", file=sys.stderr)
        warnings.append(message)

    for root in roots:
        for plugin, dir_name in _LOG_DIR_NAMES.items():
            log_dir = pathlib.Path(root) / dir_name
            if not log_dir.is_dir():
                continue
            for path in sorted(log_dir.glob("*.json")):
                try:
                    record = json.loads(path.read_text())
                    validate_record(record)
                except (json.JSONDecodeError, ValueError, TypeError) as exc:
                    # TypeError covers valid-JSON-but-non-object files (e.g. a bare
                    # `42` or `null`), which validate_record's `key not in record`
                    # check otherwise raises uncaught, aborting the whole scan.
                    _warn(f"skipping malformed record {path}: {exc}")
                    continue
                if record["plugin"] != plugin:
                    _warn(
                        f"skipping {path}: plugin field {record['plugin']!r} "
                        f"does not match its directory ({dir_name})"
                    )
                    continue
                run_id = record["run_id"]
                existing = by_plugin[plugin].get(run_id)
                if existing is None:
                    by_plugin[plugin][run_id] = record
                elif {k: v for k, v in existing.items() if k != "ts"} != {
                    k: v for k, v in record.items() if k != "ts"
                }:
                    _warn(
                        f"run_id {run_id!r} ({plugin}) has diverging content "
                        f"across roots (ignoring ts); keeping the first one "
                        f"found and ignoring {path}"
                    )
    return by_plugin, warnings


def _median(values: list[int]) -> float | None:
    return statistics.median(values) if values else None


def compute_ar_stats(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    recs = list(records.values())
    n = len(recs)
    outcomes: dict[str, int] = {}
    rounds_run: list[int] = []
    agent_dispatches: list[int] = []
    forced_round_samples: list[dict[str, int]] = []
    phase_d_records_with_field = 0
    phase_d_eligible = 0
    phase_d_ran = 0
    phase_d_with_findings = 0

    for record in recs:
        detail = record["detail"]
        outcomes[record["outcome"]] = outcomes.get(record["outcome"], 0) + 1
        if "rounds_run" in detail:
            rounds_run.append(detail["rounds_run"])
        if "agent_dispatches" in detail:
            agent_dispatches.append(detail["agent_dispatches"])
        forced_round_samples.extend(detail.get("forced_rounds", []))
        if "post_implementation_review" in detail:
            phase_d_records_with_field += 1
        for run in detail.get("post_implementation_review", {}).get("runs", []):
            phase_d_eligible += 1
            if run.get("ran"):
                phase_d_ran += 1
                if run.get("findings", 0) > 0:
                    phase_d_with_findings += 1

    return {
        "n": n,
        "outcomes": outcomes,
        "rounds_run_median": _median(rounds_run),
        "agent_dispatches_median": _median(agent_dispatches),
        # Records with the post_implementation_review field at all, vs. how many
        # of those actually logged an eligible run — keeps "field absent" (older
        # records, or the feature never firing) visibly distinct from "present
        # but not yet run" instead of both collapsing into phase_d_eligible.
        "phase_d_records_with_field": phase_d_records_with_field,
        "phase_d_eligible": phase_d_eligible,
        "phase_d_ran": phase_d_ran,
        "phase_d_hit_rate": (
            (phase_d_with_findings / phase_d_ran) if phase_d_ran else None
        ),
        "forced_round_samples": forced_round_samples,
        "forced_round_frequency": (len(forced_round_samples) / n) if n else None,
    }


_LOC_BUCKET_EDGES = [50, 100, 150, 200, 300]


def _loc_bucket(loc: int) -> str:
    for edge in _LOC_BUCKET_EDGES:
        if loc < edge:
            return f"<{edge}"
    return f">={_LOC_BUCKET_EDGES[-1]}"


def compute_pr_stats(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    recs = list(records.values())
    n = len(recs)
    outcomes: dict[str, int] = {}
    verdicts_total = {"accepted": 0, "modified": 0, "rejected": 0, "deferred": 0}
    loc_by_bucket: dict[str, dict[str, int]] = {}
    gate_present = 0

    for record in recs:
        detail = record["detail"]
        outcome = record["outcome"]
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
        verdicts_field: dict[str, int] = detail.get("verdicts") or {}
        for key, count in verdicts_field.items():
            if key in verdicts_total:
                verdicts_total[key] += count
        gate = detail.get("gate")
        if gate and gate.get("estimated_loc_total") is not None:
            gate_present += 1
            bucket = _loc_bucket(gate["estimated_loc_total"])
            counts = loc_by_bucket.setdefault(
                bucket, {"total": 0, "decompose_required": 0}
            )
            counts["total"] += 1
            if outcome == "decompose-required":
                counts["decompose_required"] += 1

    return {
        "n": n,
        "outcomes": outcomes,
        "decompose_rate": (outcomes.get("decompose-required", 0) / n) if n else None,
        "verdicts_total": verdicts_total,
        "loc_by_bucket": loc_by_bucket,
        # How many of the n records actually carry gate data — the LOC-vs-outcome
        # curve below is only ever drawn from this subset, which can be a small
        # fraction of n (the gate feature was added recently). Surfaced so the
        # report states its own sample size instead of implying full coverage.
        "gate_present": gate_present,
    }
