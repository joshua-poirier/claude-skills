"""Read-side aggregation of SI-0 run-metrics logs into a baseline report (SI-1)."""

from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys
from collections import Counter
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
    occurrence (roots are scanned in the order given). Roots that don't exist,
    malformed files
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
        # A missing root (stale or mistyped sibling-worktree path) would
        # otherwise contribute zero records indistinguishably from a root that
        # legitimately has no logs, silently shrinking a corpus that gets
        # published to a shared epic ticket.
        if not pathlib.Path(root).is_dir():
            _warn(f"root {root!r} is not a directory — skipped, contributed no records")
            continue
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
    forced_round_runs: list[dict[str, Any]] = []
    phase_d_records_with_field = 0
    phase_d_eligible = 0
    phase_d_ran = 0
    phase_d_with_findings = 0

    for record in recs:
        detail = record["detail"]
        outcomes[record["outcome"]] = outcomes.get(record["outcome"], 0) + 1
        # `is not None` (not just key presence) because at least one real
        # SI-0 record has agent_dispatches explicitly null (the schema says
        # it's normally an int, but validate_record doesn't enforce detail's
        # internal field types) — statistics.median() can't compare None.
        if detail.get("rounds_run") is not None:
            rounds_run.append(detail["rounds_run"])
        if detail.get("agent_dispatches") is not None:
            agent_dispatches.append(detail["agent_dispatches"])
        # Kept per-run (not flattened) so the run_id / rounds_run association
        # survives aggregation; flattening discards it irrecoverably. Note this
        # pairing is NOT a LOC-vs-rounds-to-converge curve — see the caveats in
        # render_report for why `lines` can't serve as diff size.
        forced: list[dict[str, Any]] = detail.get("forced_rounds") or []
        if forced:
            forced_round_runs.append(
                {
                    "run_id": record["run_id"],
                    "rounds_run": detail.get("rounds_run"),
                    "forced_count": len(forced),
                    "max_lines": max((sample.get("lines") or 0) for sample in forced),
                    # A round forced at N means round N+1 ran, so rounds_run must
                    # exceed N. Records that violate this are inconsistent on the
                    # emit side (out of scope to fix here, SI-0) — flag them
                    # rather than letting them quietly distort the table.
                    "inconsistent": detail.get("rounds_run") is not None
                    and max((sample.get("round") or 0) for sample in forced)
                    >= detail["rounds_run"],
                }
            )
        if "post_implementation_review" in detail:
            phase_d_records_with_field += 1
        phase_d: dict[str, Any] = detail.get("post_implementation_review") or {}
        runs: list[dict[str, Any]] = phase_d.get("runs") or []
        for run in runs:
            phase_d_eligible += 1
            if run.get("ran"):
                phase_d_ran += 1
                if run.get("findings", 0) > 0:
                    phase_d_with_findings += 1

    return {
        "n": n,
        "outcomes": outcomes,
        "rounds_run_median": _median(rounds_run),
        # The median alone hides a strongly bimodal shape (most runs converge in
        # one round, a tail runs to the cap), which is exactly the evidence a
        # max_rounds decision needs — so report the distribution too.
        "rounds_distribution": dict(sorted(Counter(rounds_run).items())),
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
        "forced_round_runs": forced_round_runs,
        "forced_rounds_total": sum(run["forced_count"] for run in forced_round_runs),
        # Frequency is runs-with-a-forced-round / runs, NOT forced-rounds / runs:
        # one run can force several rounds, so the latter overstates the share of
        # affected runs and isn't even bounded by 1.
        "forced_round_frequency": (len(forced_round_runs) / n) if n else None,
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


def token_null_rate(records: list[dict[str, Any]]) -> tuple[int, int]:
    total = len(records)
    non_null = sum(1 for record in records if record.get("tokens") is not None)
    return non_null, total


def render_report(
    ar_stats: dict[str, Any],
    pr_stats: dict[str, Any],
    tokens_non_null: int,
    tokens_total: int,
    data_quality_notes: list[str],
) -> str:
    lines = ["# Run-Metrics Baseline Analysis (SI-1)", ""]

    lines += [
        "## Corpus",
        "",
        f"- adversarial-review: {ar_stats['n']} unique runs",
        f"- adversarial-plan-review: {pr_stats['n']} unique runs",
        "",
    ]

    lines += [
        "## adversarial-review: outcomes & rounds",
        "",
        "| Outcome | Count |",
        "|---|---|",
    ]
    for outcome, count in sorted(ar_stats["outcomes"].items()):
        lines.append(f"| {outcome} | {count} |")
    lines.append("")
    if ar_stats["rounds_run_median"] is not None:
        lines.append(
            f"Median rounds-to-converge: **{ar_stats['rounds_run_median']}** "
            f"(n={ar_stats['n']})"
        )
    else:
        lines.append(
            "Median rounds-to-converge: no data "
            "(`rounds_run` absent from every record)."
        )
    if ar_stats["agent_dispatches_median"] is not None:
        lines.append(
            f"Median agent dispatches/run: **{ar_stats['agent_dispatches_median']}**"
        )
    if ar_stats["rounds_distribution"]:
        lines += [
            "",
            "| Rounds run | Runs |",
            "|---|---|",
        ]
        for rounds, count in ar_stats["rounds_distribution"].items():
            lines.append(f"| {rounds} | {count} |")
    lines.append("")

    lines += ["## adversarial-review: Phase D hit rate", ""]
    lines.append(
        f"{ar_stats['phase_d_records_with_field']}/{ar_stats['n']} corpus records "
        "carry Phase D data at all (the rest predate the feature or have it "
        "disabled)."
    )
    if ar_stats["phase_d_ran"]:
        lines.append(
            f"Phase D ran {ar_stats['phase_d_ran']}/{ar_stats['phase_d_eligible']} "
            f"eligible times; of those, **{ar_stats['phase_d_hit_rate']:.0%}** "
            "added new findings."
        )
    else:
        lines.append("Phase D never ran in this corpus — no hit-rate data yet.")
    lines.append("")

    lines += [
        "## adversarial-review: forced-round frequency & implementer output size",
        "",
    ]
    if ar_stats["forced_round_runs"]:
        lines.append(
            f"Forced-round frequency: **{ar_stats['forced_round_frequency']:.0%}** "
            f"({len(ar_stats['forced_round_runs'])} of {ar_stats['n']} runs forced "
            f"at least one round; {ar_stats['forced_rounds_total']} forced rounds "
            "in total)."
        )
        lines += [
            "",
            "Per run with a forced round. Read this as implementer-output size, "
            "**not** as a LOC-vs-rounds-to-converge curve: `forced_rounds[].lines` "
            "is `implementer_added_lines_this_round` — the implementer's own fix "
            "output, counted as all uncommitted additions since the prior round's "
            "baseline (so it accumulates across forced follow-up rounds), not the "
            "size of the change under review. It is also censored (recorded only "
            "at or above `force_round_min_new_lines`, default 50), and a forced "
            "round normally adds +1 to `rounds_run`. The two columns are "
            "therefore partly tautological and cannot locate a knee:",
            "",
            "| Run | Forced rounds | Max implementer lines added | Rounds run |",
            "|---|---|---|---|",
        ]
        for run in ar_stats["forced_round_runs"]:
            rounds_run = run["rounds_run"] if run["rounds_run"] is not None else "n/a"
            flag = " ⚠️" if run["inconsistent"] else ""
            lines.append(
                f"| {run['run_id']} | {run['forced_count']} | "
                f"{run['max_lines']} | {rounds_run}{flag} |"
            )
        if any(run["inconsistent"] for run in ar_stats["forced_round_runs"]):
            lines += [
                "",
                "⚠️ = `rounds_run` is not greater than the round that was forced, "
                "which is impossible (forcing round N runs round N+1). These "
                "records are inconsistent on the emit side; treat their "
                "`rounds_run` as unreliable.",
            ]
    else:
        lines.append(
            "Forced-round frequency: **0%** — no run in this corpus has ever "
            "forced a round. No diff-size-vs-rounds data points exist yet; "
            "the LOC knee cannot be validated from this field until at least "
            "one forced round is logged."
        )
    lines.append("")

    lines += [
        "## adversarial-plan-review: outcomes & LOC gate",
        "",
        "| Outcome | Count |",
        "|---|---|",
    ]
    for outcome, count in sorted(pr_stats["outcomes"].items()):
        lines.append(f"| {outcome} | {count} |")
    lines.append("")
    if pr_stats["decompose_rate"] is not None:
        lines.append(f"Decompose-required rate: **{pr_stats['decompose_rate']:.0%}**")
    lines.append("")

    lines += [
        '### Estimated LOC vs. decompose-required (substitutes for "LOC vs. '
        'rounds-to-converge")',
        "",
        f"Caveat: gate data present for {pr_stats['gate_present']}/{pr_stats['n']} "
        "adversarial-plan-review records (the LOC-estimator/gate feature was "
        "added recently) — the table below is drawn only from that subset, "
        "not the full corpus.",
        "",
        "| LOC bucket | Runs | Decompose-required |",
        "|---|---|---|",
    ]
    bucket_order = [f"<{edge}" for edge in _LOC_BUCKET_EDGES] + [
        f">={_LOC_BUCKET_EDGES[-1]}"
    ]
    for bucket in bucket_order:
        counts = pr_stats["loc_by_bucket"].get(bucket)
        if counts:
            lines.append(
                f"| {bucket} | {counts['total']} | {counts['decompose_required']} |"
            )
    lines.append("")
    # Must stay conditional on the same data the forced-round section renders:
    # hardcoding "zero forced-round samples" made the report contradict its own
    # table the moment the corpus grew a forced round.
    if ar_stats["forced_round_runs"]:
        ar_curve_note = (
            "adversarial-review still has no per-run diff-size field: the only "
            f"line counts it records are the implementer-output sizes from the "
            f"{len(ar_stats['forced_round_runs'])}/{ar_stats['n']} runs in the "
            "forced-round table above, which measure the fix rather than the "
            "change under review and are censored at `force_round_min_new_lines`. "
            "A true LOC-vs-rounds curve for adversarial-review is therefore not "
            "yet possible from this data; the LOC-gate table above is the "
            "substitute."
        )
    else:
        ar_curve_note = (
            "adversarial-review has no per-run diff-size field and (per the "
            "section above) zero forced-round samples to correlate against its "
            "own `rounds_run`, so a true LOC-vs-rounds curve for "
            "adversarial-review is not yet possible from this data."
        )
    lines.append(
        "Note: adversarial-plan-review is single-round by design "
        "(`max_rounds=1`), so there is no rounds-to-converge axis for this "
        "plugin — the table above substitutes estimated LOC vs. whether the "
        f"decompose gate fired. {ar_curve_note}"
    )
    lines.append("")

    lines += [
        "## Token accounting",
        "",
        f"{tokens_non_null}/{tokens_total} runs have non-null `tokens` — "
        "per-agent token accounting is not yet backfilled (reserved field, "
        "schema_version 1).",
        "",
    ]

    if data_quality_notes:
        lines += ["## Data-quality notes", ""]
        lines += [f"- {note}" for note in data_quality_notes]
        lines.append("")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Aggregate SI-0 run-metrics logs into a baseline report."
    )
    parser.add_argument(
        "roots",
        nargs="*",
        default=["."],
        help="Repo/worktree root(s) containing <plugin>-log/ dirs (deduped by run_id).",
    )
    parser.add_argument(
        "--note",
        dest="notes",
        action="append",
        default=[],
        help="Extra data-quality note to append to the report (repeatable).",
    )
    args = parser.parse_args()

    by_plugin, warnings = discover_records(args.roots)
    ar_records = by_plugin["adversarial-review"]
    pr_records = by_plugin["adversarial-plan-review"]
    ar_stats = compute_ar_stats(ar_records)
    pr_stats = compute_pr_stats(pr_records)
    tokens_non_null, tokens_total = token_null_rate(
        list(ar_records.values()) + list(pr_records.values())
    )

    # discover_records' own skip/divergence warnings ride along in the report
    # (not just stderr) so a regenerated report always self-documents its own
    # corpus gaps; --note lets the operator append further caveats (e.g. the
    # substra data-quality note in Task 7) without hand-editing the output.
    report = render_report(
        ar_stats,
        pr_stats,
        tokens_non_null,
        tokens_total,
        data_quality_notes=warnings + args.notes,
    )
    print(report)


if __name__ == "__main__":
    main()
