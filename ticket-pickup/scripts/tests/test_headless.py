import json
from pathlib import Path
from typing import Any

import pytest
from headless import parse_stream, usage_verdict

_RESULT: dict[str, Any] = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "session_id": "s-1",
    "permission_denials": [],
    "usage": {"input_tokens": 1},
    "modelUsage": {"m": {"costUSD": 0.1}},
    "total_cost_usd": 0.1,
}
_INIT: dict[str, Any] = {"type": "system", "subtype": "init", "session_id": "s-1"}


def _write_log(tmp_path: Path, events: list[dict[str, Any] | str]) -> Path:
    log = tmp_path / "stream.jsonl"
    log.write_text(
        "\n".join(e if isinstance(e, str) else json.dumps(e) for e in events) + "\n"
    )
    return log


def _rate(windows: dict[str, Any], status: str = "allowed") -> dict[str, Any]:
    return {
        "type": "rate_limit_event",
        "rate_limit_info": {"status": status, "unifiedWindows": windows},
    }


def test_parse_normal_result(tmp_path: Path) -> None:
    parsed = parse_stream(_write_log(tmp_path, [_INIT, _RESULT]))
    assert parsed["ok"] is True
    assert parsed["session_id"] == "s-1"
    assert parsed["subtype"] == "success"
    assert parsed["total_cost_usd"] == 0.1
    assert parsed["usage"] == _RESULT["usage"]
    assert parsed["model_usage"] == _RESULT["modelUsage"]
    assert parsed["usage_exhausted"] is False


def test_parse_permission_denials_not_ok(tmp_path: Path) -> None:
    denial = {"tool_name": "Bash", "tool_input": {"command": "gh auth status"}}
    result = {**_RESULT, "permission_denials": [denial]}
    parsed = parse_stream(_write_log(tmp_path, [_INIT, result]))
    assert parsed["ok"] is False
    assert len(parsed["permission_denials"]) == 1


def test_parse_no_result_not_ok(tmp_path: Path) -> None:
    parsed = parse_stream(_write_log(tmp_path, [_INIT]))
    assert parsed["ok"] is False
    assert parsed["subtype"] is None


def test_parse_missing_log(tmp_path: Path) -> None:
    parsed = parse_stream(tmp_path / "nope.jsonl")
    assert parsed["ok"] is False
    assert parsed["remaining"] == {}
    assert parsed["session_id"] is None


def test_parse_seven_day_only(tmp_path: Path) -> None:
    events = [_INIT, _rate({"seven_day": {"utilization": 0.75}}), _RESULT]
    assert parse_stream(_write_log(tmp_path, events))["remaining"] == {
        "seven_day": 25.0
    }


def test_parse_two_windows(tmp_path: Path) -> None:
    windows = {"five_hour": {"utilization": 0.28}, "seven_day": {"utilization": 0.5}}
    parsed = parse_stream(_write_log(tmp_path, [_rate(windows)]))
    assert parsed["remaining"] == {"five_hour": 72.0, "seven_day": 50.0}


def test_parse_uses_last_rate_limit_event(tmp_path: Path) -> None:
    events = [
        _rate({"five_hour": {"utilization": 0.1}, "seven_day": {"utilization": 0.1}}),
        _rate({"five_hour": {"utilization": 0.6}}),
    ]
    assert parse_stream(_write_log(tmp_path, events))["remaining"] == {
        "five_hour": 40.0
    }


def test_parse_invalid_utilization_dropped(tmp_path: Path) -> None:
    windows = {
        "five_hour": {"utilization": 1.5},
        "seven_day": {"utilization": "0.2"},
        "other": {"utilization": True},
    }
    assert parse_stream(_write_log(tmp_path, [_rate(windows)]))["remaining"] == {}


def test_parse_skips_garbage_lines(tmp_path: Path) -> None:
    events: list[dict[str, Any] | str] = [
        "not json",
        "[1,2]",
        _INIT,
        _RESULT,
        '{"type": "res',
    ]
    assert parse_stream(_write_log(tmp_path, events))["ok"] is True


def test_parse_rejected_rate_limit_exhausted(tmp_path: Path) -> None:
    events = [_rate({}, status="rejected")]
    assert parse_stream(_write_log(tmp_path, events))["usage_exhausted"] is True


def test_parse_429_result_exhausted(tmp_path: Path) -> None:
    result = {**_RESULT, "is_error": True, "api_error_status": 429}
    parsed = parse_stream(_write_log(tmp_path, [_INIT, result]))
    assert parsed["usage_exhausted"] is True
    assert parsed["ok"] is False


@pytest.mark.parametrize(
    ("remaining", "expected"),
    [
        ({"five_hour": 24}, "low"),
        ({"five_hour": 25}, "low"),
        ({"five_hour": 26}, "ok"),
        ({"seven_day": 4}, "low"),
        ({"seven_day": 5}, "low"),
        ({"seven_day": 6}, "ok"),
        ({"five_hour": 80, "seven_day": 5}, "low"),
        ({"five_hour": 80, "seven_day": 50}, "ok"),
        ({}, "unknown"),
        ({"other": 10}, "unknown"),
    ],
)
def test_usage_verdict_table(remaining: dict[str, float], expected: str) -> None:
    assert usage_verdict(remaining) == expected


def test_usage_verdict_custom_limits() -> None:
    assert usage_verdict({"five_hour": 40}, session_limit=50) == "low"


def test_parse_last_result_wins(tmp_path: Path) -> None:
    bad = {**_RESULT, "is_error": True}
    parsed = parse_stream(_write_log(tmp_path, [_INIT, _RESULT, bad]))
    assert parsed["ok"] is False
    assert parsed["is_error"] is True


def test_parse_session_id_falls_back_to_result(tmp_path: Path) -> None:
    assert parse_stream(_write_log(tmp_path, [_RESULT]))["session_id"] == "s-1"
