from typing import Any

import pytest
from run_metrics import build_record
from validate_shapes import (
    _validate_location,
    validate_issue_verdict,
    validate_issue_verdicts,
    validate_meta_critic_output,
    validate_reviewer_issue,
    validate_run_metrics_record,
)


def _valid_location():
    return {"file": "src/app.py", "side": "new", "start_line": 10, "end_line": 12}


def test_validate_location_accepts_valid_location():
    _validate_location(_valid_location(), "ctx")  # must not raise


def test_validate_location_rejects_non_dict():
    with pytest.raises(ValueError, match="location"):
        _validate_location("not a dict", "ctx")


def test_validate_location_rejects_missing_file():
    loc = _valid_location()
    del loc["file"]
    with pytest.raises(ValueError, match="file"):
        _validate_location(loc, "ctx")


def test_validate_location_rejects_bad_side():
    loc = _valid_location()
    loc["side"] = "sideways"
    with pytest.raises(ValueError, match="side"):
        _validate_location(loc, "ctx")


def test_validate_location_rejects_non_integer_line():
    loc = _valid_location()
    loc["start_line"] = "10"
    with pytest.raises(ValueError, match="start_line"):
        _validate_location(loc, "ctx")


def _valid_reviewer_issue():
    return {
        "reviewer": "generalist",
        "issues": [
            {
                "source_issue_id": "r1",
                "severity": "high",
                "title": "Unchecked None",
                "explanation": "Crashes on empty input",
                "suggestion": "Add a guard",
                "location": _valid_location(),
            }
        ],
    }


def test_validate_reviewer_issue_accepts_valid_payload():
    validate_reviewer_issue(_valid_reviewer_issue())  # must not raise


def test_validate_reviewer_issue_rejects_bad_reviewer_name():
    payload = _valid_reviewer_issue()
    payload["reviewer"] = "not-a-reviewer"
    with pytest.raises(ValueError, match="reviewer"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_rejects_non_string_reviewer():
    payload: dict[str, Any] = _valid_reviewer_issue()
    payload["reviewer"] = ["generalist"]
    with pytest.raises(ValueError, match="reviewer"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_rejects_bad_severity():
    payload: dict[str, Any] = _valid_reviewer_issue()
    payload["issues"][0]["severity"] = "urgent"
    with pytest.raises(ValueError, match="severity"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_rejects_duplicate_source_issue_id():
    payload: dict[str, Any] = _valid_reviewer_issue()
    payload["issues"].append(dict(payload["issues"][0]))
    with pytest.raises(ValueError, match="not unique"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_accepts_missing_prior_issue_actions():
    payload = _valid_reviewer_issue()
    assert "prior_issue_actions" not in payload
    validate_reviewer_issue(payload)  # must not raise -- key is optional


def test_validate_reviewer_issue_rejects_withdrawn_without_justification():
    payload = _valid_reviewer_issue()
    payload["prior_issue_actions"] = [{"issue_id": "AR-1", "disposition": "withdrawn"}]
    with pytest.raises(ValueError, match="justification"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_rejects_dangling_superseded_replacement():
    payload = _valid_reviewer_issue()
    payload["prior_issue_actions"] = [
        {
            "issue_id": "AR-1",
            "disposition": "superseded",
            "replacement_source_issue_id": "does-not-exist",
        }
    ]
    with pytest.raises(ValueError, match="does not match"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_accepts_valid_superseded_replacement():
    payload = _valid_reviewer_issue()
    payload["prior_issue_actions"] = [
        {
            "issue_id": "AR-1",
            "disposition": "superseded",
            "replacement_source_issue_id": "r1",
        }
    ]
    validate_reviewer_issue(payload)  # must not raise


def test_validate_reviewer_issue_rejects_non_dict_payload():
    with pytest.raises(ValueError, match="must be an object"):
        validate_reviewer_issue(["not", "a", "dict"])


def test_validate_reviewer_issue_rejects_non_list_issues():
    payload = _valid_reviewer_issue()
    payload["issues"] = "none"
    with pytest.raises(ValueError, match="issues"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_rejects_non_dict_issue_entry():
    payload: dict[str, Any] = _valid_reviewer_issue()
    payload["issues"] = ["not a dict"]
    with pytest.raises(ValueError, match=r"issues\[0\]"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_rejects_non_list_prior_issue_actions():
    payload = _valid_reviewer_issue()
    payload["prior_issue_actions"] = "none"
    with pytest.raises(ValueError, match="prior_issue_actions"):
        validate_reviewer_issue(payload)


def _valid_meta_critic_output() -> dict[str, Any]:
    return {
        "curated_issues": [
            {
                "root_cause_category": "correctness-null-handling",
                "severity": "high",
                "title": "Unchecked None",
                "explanation": "Crashes on empty input",
                "suggestion": "Add a guard",
                "location": _valid_location(),
                "sources": [
                    {"reviewer": "generalist", "source_issue_id": "r1", "round": 1}
                ],
            }
        ],
        "round_summary": "One issue found.",
        "conflicts_resolved": [],
    }


def test_validate_meta_critic_output_accepts_valid_payload():
    validate_meta_critic_output(_valid_meta_critic_output())  # must not raise


def test_validate_meta_critic_output_rejects_empty_sources():
    payload = _valid_meta_critic_output()
    payload["curated_issues"][0]["sources"] = []
    with pytest.raises(ValueError, match="sources"):
        validate_meta_critic_output(payload)


def test_validate_meta_critic_output_rejects_bad_source_reviewer():
    payload = _valid_meta_critic_output()
    payload["curated_issues"][0]["sources"][0]["reviewer"] = "not-a-reviewer"
    with pytest.raises(ValueError, match="reviewer"):
        validate_meta_critic_output(payload)


def test_validate_meta_critic_output_rejects_missing_root_cause_category():
    payload = _valid_meta_critic_output()
    del payload["curated_issues"][0]["root_cause_category"]
    with pytest.raises(ValueError, match="root_cause_category"):
        validate_meta_critic_output(payload)


def test_validate_meta_critic_output_accepts_populated_conflicts_resolved():
    payload = _valid_meta_critic_output()
    payload["conflicts_resolved"] = [
        {
            "conflicting_sources": [
                {"reviewer": "generalist", "source_issue_id": "r1"}
            ],
            "resolution": "Kept the higher-severity finding.",
        }
    ]
    validate_meta_critic_output(payload)  # must not raise


def test_validate_meta_critic_output_rejects_missing_round_summary():
    payload = _valid_meta_critic_output()
    del payload["round_summary"]
    with pytest.raises(ValueError, match="round_summary"):
        validate_meta_critic_output(payload)


def test_validate_meta_critic_output_rejects_non_dict_payload():
    with pytest.raises(ValueError, match="must be an object"):
        validate_meta_critic_output(["not", "a", "dict"])


def test_validate_meta_critic_output_rejects_non_list_curated_issues():
    payload = _valid_meta_critic_output()
    payload["curated_issues"] = "none"
    with pytest.raises(ValueError, match="curated_issues"):
        validate_meta_critic_output(payload)


def test_validate_meta_critic_output_rejects_non_dict_curated_issue_entry():
    payload = _valid_meta_critic_output()
    payload["curated_issues"] = ["not a dict"]
    with pytest.raises(ValueError, match=r"curated_issues\[0\]"):
        validate_meta_critic_output(payload)


def test_validate_meta_critic_output_rejects_non_list_sources():
    payload = _valid_meta_critic_output()
    payload["curated_issues"][0]["sources"] = "none"
    with pytest.raises(ValueError, match="sources"):
        validate_meta_critic_output(payload)


def test_validate_meta_critic_output_rejects_non_list_conflicts_resolved():
    payload = _valid_meta_critic_output()
    payload["conflicts_resolved"] = "none"
    with pytest.raises(ValueError, match="conflicts_resolved"):
        validate_meta_critic_output(payload)


def test_validate_issue_verdict_accepts_valid_accepted():
    valid = {"issue_id": "AR-1-001", "verdict": "accepted"}
    validate_issue_verdict(valid)  # must not raise


def test_validate_issue_verdict_rejects_non_dict():
    with pytest.raises(ValueError, match="must be an object"):
        validate_issue_verdict(["not", "a", "dict"])


def test_validate_issue_verdict_rejects_bad_verdict_value():
    with pytest.raises(ValueError, match="verdict"):
        validate_issue_verdict({"issue_id": "AR-1-001", "verdict": "maybe"})


def test_validate_issue_verdict_rejects_rejected_without_justification():
    with pytest.raises(ValueError, match="justification"):
        validate_issue_verdict({"issue_id": "AR-1-001", "verdict": "rejected"})


def test_validate_issue_verdict_rejects_deferred_without_justification():
    with pytest.raises(ValueError, match="justification"):
        validate_issue_verdict({"issue_id": "AR-1-001", "verdict": "deferred"})


def test_validate_issue_verdict_rejects_modified_without_implementer_notes():
    with pytest.raises(ValueError, match="implementer_notes"):
        validate_issue_verdict({"issue_id": "AR-1-001", "verdict": "modified"})


def test_validate_issue_verdict_accepts_modified_with_notes():
    validate_issue_verdict(
        {
            "issue_id": "AR-1-001",
            "verdict": "modified",
            "implementer_notes": "Applied a narrower fix.",
        }
    )  # must not raise


def test_validate_issue_verdicts_rejects_non_array():
    with pytest.raises(ValueError, match="array"):
        validate_issue_verdicts({"issue_id": "AR-1-001", "verdict": "accepted"})


def test_validate_issue_verdicts_prefixes_index_on_failure():
    with pytest.raises(ValueError, match=r"verdicts\[1\]"):
        validate_issue_verdicts(
            [
                {"issue_id": "AR-1-001", "verdict": "accepted"},
                {"issue_id": "AR-1-002", "verdict": "rejected"},
            ]
        )


def test_validate_issue_verdicts_accepts_valid_array():
    validate_issue_verdicts(
        [
            {"issue_id": "AR-1-001", "verdict": "accepted"},
            {
                "issue_id": "AR-1-002",
                "verdict": "rejected",
                "justification": "Not a real bug.",
            },
        ]
    )  # must not raise


def _valid_run_metrics_record():
    return build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail={"rounds_run": 1},
    )


def test_validate_run_metrics_record_accepts_valid_record():
    validate_run_metrics_record(_valid_run_metrics_record())  # must not raise


def test_validate_run_metrics_record_rejects_bad_mode():
    bad_record = _valid_run_metrics_record()
    bad_record["mode"] = "bogus"
    with pytest.raises(ValueError, match="mode"):
        validate_run_metrics_record(bad_record)
