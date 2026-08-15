import json
import pathlib
from typing import Any

from analyze_run_metrics import compute_ar_stats, discover_records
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
