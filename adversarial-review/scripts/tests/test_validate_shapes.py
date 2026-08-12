from typing import Any

import pytest
from validate_shapes import _validate_location, validate_reviewer_issue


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
