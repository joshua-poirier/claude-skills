import json
import pathlib
from typing import Any

from analyze_run_metrics import (
    compute_ar_stats,
    compute_pr_stats,
    discover_records,
    render_report,
    token_null_rate,
)
from run_metrics import build_record


def _ar_detail(**overrides: Any) -> dict[str, Any]:
    detail = {
        "base_ref": "origin/main",
        "head_sha": "abc123",
        "head_drifted": False,
        "rounds_run": 1,
        "max_rounds": 5,
        "reviewers_configured": ["generalist"],
        "skipped_reviewers": [],
        "per_reviewer_rounds": {"generalist": 1},
        "blocked_reviewers": [],
        "forced_rounds": [],
        "agent_dispatches": 3,
        "issue_counts": {
            "total": 0,
            "open": 0,
            "by_status": {
                "accepted": 0,
                "modified": 0,
                "rejected": 0,
                "deferred": 0,
                "resolved": 0,
                "withdrawn": 0,
            },
        },
        "publish_status": "skipped:no-open-pr",
    }
    detail.update(overrides)
    return detail


def _write(
    root: pathlib.Path, plugin: str, run_id: str, **detail_overrides: Any
) -> None:
    outcome = "converged-clean" if plugin == "adversarial-review" else "no-findings"
    detail = (
        _ar_detail(**detail_overrides)
        if plugin == "adversarial-review"
        else {"gate": None, "verdicts": None}
    )
    record = build_record(
        run_id=run_id, plugin=plugin, mode="apply", outcome=outcome, detail=detail
    )
    dir_name = (
        "adversarial-review-log"
        if plugin == "adversarial-review"
        else "adversarial-plan-review-log"
    )
    log_dir = root / dir_name
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{run_id}.json").write_text(json.dumps(record))


def test_discover_records_reads_one_root(tmp_path: pathlib.Path) -> None:
    _write(tmp_path, "adversarial-review", "20260604T143022")
    by_plugin, warnings = discover_records([str(tmp_path)])
    assert list(by_plugin["adversarial-review"].keys()) == ["20260604T143022"]
    assert by_plugin["adversarial-plan-review"] == {}
    assert warnings == []


def test_discover_records_dedupes_shared_run_id_across_roots(
    tmp_path: pathlib.Path,
) -> None:
    root_a = tmp_path / "a"
    root_b = tmp_path / "b"
    _write(root_a, "adversarial-plan-review", "20260607T123047")
    _write(root_b, "adversarial-plan-review", "20260607T123047")
    _write(root_b, "adversarial-plan-review", "20260609T190008")
    by_plugin, warnings = discover_records([str(root_a), str(root_b)])
    assert sorted(by_plugin["adversarial-plan-review"].keys()) == [
        "20260607T123047",
        "20260609T190008",
    ]
    # Both writes of 20260607T123047 use the fixed {"gate": None, "verdicts": None}
    # detail, so only `ts` can differ across roots — and discover_records ignores
    # `ts` when comparing, so this is a clean dedupe with no divergence warning.
    assert warnings == []


def test_discover_records_warns_on_diverging_content_for_same_run_id(
    tmp_path: pathlib.Path,
) -> None:
    root_a = tmp_path / "a"
    root_b = tmp_path / "b"
    _write(root_a, "adversarial-review", "20260607T123047", rounds_run=1)
    _write(root_b, "adversarial-review", "20260607T123047", rounds_run=3)
    by_plugin, warnings = discover_records([str(root_a), str(root_b)])
    # First occurrence (root_a) wins, but the divergence is reported.
    assert (
        by_plugin["adversarial-review"]["20260607T123047"]["detail"]["rounds_run"] == 1
    )
    assert any("diverging content" in warning for warning in warnings)


def test_discover_records_skips_malformed_or_non_dict_records(
    tmp_path: pathlib.Path, capsys: Any
) -> None:
    log_dir = tmp_path / "adversarial-review-log"
    log_dir.mkdir()
    (log_dir / "broken.json").write_text("not json")
    (log_dir / "scalar.json").write_text("42")  # valid JSON, not an object
    _write(tmp_path, "adversarial-review", "20260604T143022")
    by_plugin, warnings = discover_records([str(tmp_path)])
    assert list(by_plugin["adversarial-review"].keys()) == ["20260604T143022"]
    stderr = capsys.readouterr().err
    assert "broken.json" in stderr
    assert "scalar.json" in stderr
    assert any("broken.json" in warning for warning in warnings)
    assert any("scalar.json" in warning for warning in warnings)


def test_discover_records_ignores_missing_log_dirs(tmp_path: pathlib.Path) -> None:
    by_plugin, warnings = discover_records([str(tmp_path)])
    assert by_plugin == {"adversarial-review": {}, "adversarial-plan-review": {}}
    assert warnings == []


def _ar_record(
    run_id: str, outcome: str = "converged-clean", **detail_overrides: Any
) -> dict[str, Any]:
    return build_record(
        run_id=run_id,
        plugin="adversarial-review",
        mode="apply",
        outcome=outcome,
        detail=_ar_detail(**detail_overrides),
    )


def test_compute_ar_stats_outcome_counts_and_median_rounds() -> None:
    records = {
        "r1": _ar_record("r1", rounds_run=1),
        "r2": _ar_record("r2", rounds_run=3),
        "r3": _ar_record("r3", outcome="cap-hit", rounds_run=5),
    }
    stats = compute_ar_stats(records)
    assert stats["n"] == 3
    assert stats["outcomes"] == {"converged-clean": 2, "cap-hit": 1}
    assert stats["rounds_run_median"] == 3


def test_compute_ar_stats_phase_d_hit_rate() -> None:
    records = {
        "r1": _ar_record(
            "r1",
            post_implementation_review={
                "enabled": True,
                "runs": [{"round": 1, "ran": True, "findings": 2}],
            },
        ),
        "r2": _ar_record(
            "r2",
            post_implementation_review={
                "enabled": True,
                "runs": [{"round": 1, "ran": True, "findings": 0}],
            },
        ),
        "r3": _ar_record(
            "r3",
            post_implementation_review={
                "enabled": True,
                "runs": [
                    {
                        "round": 1,
                        "ran": False,
                        "findings": 0,
                        "skip_reason": "no-implementer-changes",
                    }
                ],
            },
        ),
    }
    stats = compute_ar_stats(records)
    assert stats["phase_d_eligible"] == 3
    assert stats["phase_d_ran"] == 2
    assert stats["phase_d_hit_rate"] == 0.5
    assert stats["phase_d_records_with_field"] == 3


def test_compute_ar_stats_phase_d_field_absent_is_tracked_separately() -> None:
    # r1 has no post_implementation_review key at all (older record, or the
    # feature disabled entirely) — it must not silently vanish from view; it
    # should count toward `n` but not toward phase_d_records_with_field.
    records = {"r1": _ar_record("r1")}
    stats = compute_ar_stats(records)
    assert stats["n"] == 1
    assert stats["phase_d_records_with_field"] == 0
    assert stats["phase_d_eligible"] == 0


def test_compute_ar_stats_phase_d_field_present_with_no_runs() -> None:
    # r1 has the field but an empty runs list — counts toward with_field but
    # contributes nothing to phase_d_eligible.
    records = {
        "r1": _ar_record(
            "r1", post_implementation_review={"enabled": True, "runs": []}
        ),
    }
    stats = compute_ar_stats(records)
    assert stats["phase_d_records_with_field"] == 1
    assert stats["phase_d_eligible"] == 0


def test_compute_ar_stats_forced_round_frequency_zero_case() -> None:
    records = {"r1": _ar_record("r1"), "r2": _ar_record("r2")}
    stats = compute_ar_stats(records)
    assert stats["forced_round_samples"] == []
    assert stats["forced_round_frequency"] == 0.0


def test_compute_ar_stats_forced_round_frequency_with_samples() -> None:
    records = {
        "r1": _ar_record("r1", forced_rounds=[{"round": 1, "lines": 220}]),
        "r2": _ar_record("r2"),
    }
    stats = compute_ar_stats(records)
    assert stats["forced_round_samples"] == [{"round": 1, "lines": 220}]
    assert stats["forced_round_frequency"] == 0.5


def test_compute_ar_stats_empty_corpus() -> None:
    stats = compute_ar_stats({})
    assert stats["n"] == 0
    assert stats["rounds_run_median"] is None
    assert stats["phase_d_hit_rate"] is None
    assert stats["forced_round_frequency"] is None


def _pr_record(
    run_id: str, outcome: str, loc_total: int | None, **verdict_overrides: int
) -> dict[str, Any]:
    gate = (
        None
        if loc_total is None
        else {
            "estimated_loc_total": loc_total,
            "threshold": 200,
            "allow_large": False,
            "gated": outcome == "decompose-required",
            "overridden": False,
            "estimator_failed": False,
        }
    )
    verdicts = {"accepted": 0, "modified": 0, "rejected": 0, "deferred": 0}
    verdicts.update(verdict_overrides)
    detail = {
        "plan_path": "plan.md",
        "reviewers_configured": ["completeness"],
        "skipped_reviewers": [],
        "triage_findings": 0,
        "agent_dispatches": 3,
        "issue_counts": {
            "total": 0,
            "by_severity": {
                "critical": 0,
                "high": 0,
                "medium": 0,
                "low": 0,
                "info": 0,
            },
        },
        "verdicts": verdicts if outcome != "decompose-required" else None,
        "gate": gate,
    }
    return build_record(
        run_id=run_id,
        plugin="adversarial-plan-review",
        mode="apply",
        outcome=outcome,
        detail=detail,
    )


def test_compute_pr_stats_outcome_counts_and_decompose_rate() -> None:
    records = {
        "p1": _pr_record("p1", "revised", loc_total=60),
        "p2": _pr_record("p2", "decompose-required", loc_total=350),
    }
    stats = compute_pr_stats(records)
    assert stats["n"] == 2
    assert stats["outcomes"] == {"revised": 1, "decompose-required": 1}
    assert stats["decompose_rate"] == 0.5
    assert stats["gate_present"] == 2


def test_compute_pr_stats_gate_present_excludes_null_gate_records() -> None:
    records = {
        "p1": _pr_record("p1", "revised", loc_total=60),
        "p2": _pr_record("p2", "revised", loc_total=None),
    }
    stats = compute_pr_stats(records)
    assert stats["n"] == 2
    assert stats["gate_present"] == 1


def test_compute_pr_stats_loc_bucketing() -> None:
    records = {
        "p1": _pr_record("p1", "revised", loc_total=60),
        "p2": _pr_record("p2", "revised", loc_total=180),
        "p3": _pr_record("p3", "decompose-required", loc_total=350),
    }
    stats = compute_pr_stats(records)
    assert stats["loc_by_bucket"]["<100"] == {"total": 1, "decompose_required": 0}
    assert stats["loc_by_bucket"]["<200"] == {"total": 1, "decompose_required": 0}
    assert stats["loc_by_bucket"][">=300"] == {"total": 1, "decompose_required": 1}


def test_compute_pr_stats_verdict_totals() -> None:
    records = {
        "p1": _pr_record(
            "p1", "revised", loc_total=60, accepted=4, modified=1, rejected=1
        ),
    }
    stats = compute_pr_stats(records)
    assert stats["verdicts_total"] == {
        "accepted": 4,
        "modified": 1,
        "rejected": 1,
        "deferred": 0,
    }


def test_compute_pr_stats_empty_corpus() -> None:
    stats = compute_pr_stats({})
    assert stats["n"] == 0
    assert stats["decompose_rate"] is None
    assert stats["loc_by_bucket"] == {}


def test_token_null_rate_all_null() -> None:
    records = [_ar_record("r1"), _pr_record("p1", "revised", loc_total=60)]
    non_null, total = token_null_rate(records)
    assert (non_null, total) == (0, 2)


def test_token_null_rate_counts_non_null() -> None:
    r1 = _ar_record("r1")
    r1["tokens"] = {
        "input": 100,
        "output": 50,
        "cache_read": 0,
        "cache_creation": 0,
        "total": 150,
    }
    non_null, total = token_null_rate([r1, _ar_record("r2")])
    assert (non_null, total) == (1, 2)


def test_render_report_includes_key_sections() -> None:
    ar_stats = compute_ar_stats({"r1": _ar_record("r1", rounds_run=2)})
    pr_stats = compute_pr_stats({"p1": _pr_record("p1", "revised", loc_total=60)})
    report = render_report(
        ar_stats, pr_stats, tokens_non_null=0, tokens_total=2, data_quality_notes=[]
    )
    assert "# Run-Metrics Baseline Analysis (SI-1)" in report
    assert "## adversarial-review: outcomes & rounds" in report
    assert "## adversarial-review: Phase D hit rate" in report
    assert "## adversarial-plan-review: outcomes & LOC gate" in report
    assert "## Token accounting" in report
    assert "0/2 runs have non-null `tokens`" in report
    # Sample-size caveats (findings APR-006 / APR-011): Phase D field coverage
    # and gate-data coverage must both be visible, not just the derived rates.
    assert "0/1 corpus records carry Phase D data" in report
    assert "gate data present for 1/1" in report


def test_render_report_notes_missing_forced_round_data() -> None:
    ar_stats = compute_ar_stats({"r1": _ar_record("r1")})
    pr_stats = compute_pr_stats({})
    report = render_report(
        ar_stats, pr_stats, tokens_non_null=0, tokens_total=1, data_quality_notes=[]
    )
    assert "no run in this corpus has ever forced a round" in report


def test_render_report_includes_data_quality_notes() -> None:
    ar_stats = compute_ar_stats({})
    pr_stats = compute_pr_stats({})
    report = render_report(
        ar_stats, pr_stats, 0, 0, data_quality_notes=["example caveat"]
    )
    assert "## Data-quality notes" in report
    assert "- example caveat" in report
