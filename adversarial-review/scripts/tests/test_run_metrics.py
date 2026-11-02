import json
import pathlib
from typing import Any

import pytest
from run_metrics import (
    SCHEMA_VERSION,
    build_record,
    count_guidance_sections,
    validate_record,
    write_record,
)


def _valid_ar_detail() -> dict[str, Any]:
    return {
        "base_ref": "origin/main",
        "head_sha": "abc123",
        "head_drifted": False,
        "rounds_run": 2,
        "max_rounds": 5,
        "reviewers_configured": ["generalist", "security"],
        "skipped_reviewers": [],
        "per_reviewer_rounds": {"generalist": 2, "security": 1},
        "blocked_reviewers": [],
        "forced_rounds": [],
        "agent_dispatches": 7,
        "issue_counts": {
            "total": 1,
            "open": 0,
            "by_status": {
                "accepted": 1,
                "modified": 0,
                "rejected": 0,
                "deferred": 0,
                "resolved": 0,
                "withdrawn": 0,
            },
        },
        "publish_status": "skipped:no-open-pr",
    }


def test_build_record_stamps_envelope_fields() -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    assert record["schema_version"] == SCHEMA_VERSION
    assert record["run_id"] == "20260604T143022"
    assert record["plugin"] == "adversarial-review"
    assert record["mode"] == "apply"
    assert record["outcome"] == "converged-clean"
    assert record["detail"] == _valid_ar_detail()


def test_build_record_reserves_null_tokens_by_default() -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    assert record["tokens"] is None


def test_build_record_stamps_utc_ts_when_unset() -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    # ISO-8601 UTC with trailing Z.
    assert record["ts"].endswith("Z")
    assert "T" in record["ts"]


def test_build_record_accepts_explicit_ts() -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
        ts="2026-06-04T14:35:10Z",
    )
    assert record["ts"] == "2026-06-04T14:35:10Z"


def test_validate_record_accepts_a_valid_record() -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    validate_record(record)  # must not raise


def test_validate_record_rejects_missing_envelope_key() -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    del record["run_id"]
    with pytest.raises(ValueError, match="run_id"):
        validate_record(record)


def test_validate_record_rejects_unknown_plugin() -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="not-a-plugin",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    with pytest.raises(ValueError, match="plugin"):
        validate_record(record)


def test_validate_record_rejects_bad_mode() -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="sideways",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    with pytest.raises(ValueError, match="mode"):
        validate_record(record)


def test_validate_record_rejects_outcome_for_wrong_plugin() -> None:
    # "revised" is a plan-review outcome, invalid for adversarial-review.
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="revised",
        detail=_valid_ar_detail(),
    )
    with pytest.raises(ValueError, match="outcome"):
        validate_record(record)


def test_validate_record_rejects_non_dict_detail() -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    record["detail"] = "not a dict"
    with pytest.raises(ValueError, match="detail"):
        validate_record(record)


def test_validate_record_rejects_wrong_schema_version() -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    record["schema_version"] = "999"
    with pytest.raises(ValueError, match="schema_version"):
        validate_record(record)


def test_validate_record_rejects_malformed_ts() -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    record["ts"] = "not-a-timestamp"
    with pytest.raises(ValueError, match="ts"):
        validate_record(record)


def test_write_record_writes_one_file_per_run(tmp_path: pathlib.Path) -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    written = write_record(record, root=str(tmp_path))
    expected = tmp_path / "adversarial-review-log" / "20260604T143022.json"
    assert pathlib.Path(written) == expected
    assert expected.exists()
    loaded = json.loads(expected.read_text())
    assert loaded == record


def test_write_record_uses_plan_review_dir(tmp_path: pathlib.Path) -> None:
    detail = {
        "plan_path": "/abs/plan.md",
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
        "verdicts": None,
    }
    record = build_record(
        run_id="20260604T150000",
        plugin="adversarial-plan-review",
        mode="apply",
        outcome="no-findings",
        detail=detail,
    )
    written = write_record(record, root=str(tmp_path))
    expected = tmp_path / "adversarial-plan-review-log" / "20260604T150000.json"
    assert pathlib.Path(written) == expected
    assert expected.exists()


def test_write_record_creates_missing_log_dir(tmp_path: pathlib.Path) -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    assert not (tmp_path / "adversarial-review-log").exists()
    write_record(record, root=str(tmp_path))
    assert (tmp_path / "adversarial-review-log").is_dir()


def test_write_record_validates_before_writing(tmp_path: pathlib.Path) -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    record["mode"] = "bogus"
    with pytest.raises(ValueError):
        write_record(record, root=str(tmp_path))
    # Nothing should have been written on a validation failure.
    assert not (tmp_path / "adversarial-review-log").exists()


def test_write_record_raises_on_duplicate_run_id(tmp_path: pathlib.Path) -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail=_valid_ar_detail(),
    )
    write_record(record, root=str(tmp_path))
    with pytest.raises(ValueError, match="already exists"):
        write_record(record, root=str(tmp_path))


def test_validate_record_accepts_decompose_required_outcome() -> None:
    record = build_record(
        run_id="20260604T143022",
        plugin="adversarial-plan-review",
        mode="apply",
        outcome="decompose-required",
        detail={"gate": {"gated": True}},
    )
    validate_record(record)  # must not raise


def _ar_record(**extra: Any) -> dict[str, Any]:
    return build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail={**_valid_ar_detail(), **extra},
    )


def test_guidance_sections_accepted_and_round_trips(tmp_path: pathlib.Path) -> None:
    record = _ar_record(guidance_sections={"crlf-text-mode": 2, "general": 1})
    validate_record(record)
    written = write_record(record, root=str(tmp_path))
    assert json.loads(pathlib.Path(written).read_text()) == record


def test_guidance_sections_is_optional() -> None:
    validate_record(_ar_record())  # absent key stays valid
    validate_record(_ar_record(guidance_sections={}))


@pytest.mark.parametrize(
    "bad",
    [None, [], {"": 1}, {"x": -1}, {"x": 1.5}, {"x": True}, {"x": "1"}, {1: 1}],
)
def test_guidance_sections_rejects_malformed(bad: Any) -> None:
    with pytest.raises(ValueError, match="guidance_sections"):
        validate_record(_ar_record(guidance_sections=bad))


def test_count_guidance_sections_buckets_unknown_values() -> None:
    entries = [
        {"guidance_section": "crlf-text-mode"},
        {"guidance_section": "crlf-text-mode"},
        {"guidance_section": "general"},
        {"guidance_section": "made-up"},
        {"guidance_section": None},
        {"guidance_section": ["x"]},
        {"id": "no-tag"},
    ]
    counts = count_guidance_sections(entries, ["crlf-text-mode", "ci-status"])
    assert counts == {"crlf-text-mode": 2, "general": 1, "unknown": 3}
    validate_record(_ar_record(guidance_sections=counts))


def test_count_guidance_sections_empty_when_no_tagged_entries() -> None:
    assert count_guidance_sections([{"id": "a"}], ["ci-status"]) == {}
