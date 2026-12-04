import pathlib
from typing import Any

import run_state
from loop_tier import PROFILE_FAILSAFE_TRIGGER, report, start


def _seed(tmp_path: pathlib.Path, **extra: Any) -> str:
    run_dir = str(tmp_path)
    run_state.init_run(run_dir, "ticket-pickup", 1, None, "sha")
    if extra:
        rec = run_state._read_run(run_dir)
        rec.update(extra)
        run_state._write_run(run_dir, rec)
    return run_dir


def _missing(tmp_path: pathlib.Path) -> str:
    return str(tmp_path / "nope.md")


def test_start_standard_profile_dispatches_sonnet(tmp_path):
    """Criterion: start for standard profile -> sonnet."""
    result = start(_seed(tmp_path), _missing(tmp_path), profile="standard")
    assert result["action"] == "dispatch"
    assert result["tier"] == "sonnet"


def test_start_risk_profile_dispatches_opus_with_trigger(tmp_path):
    """Criterion: start for a risk profile -> opus with a trigger."""
    result = start(_seed(tmp_path), _missing(tmp_path), profile="data-security")
    assert result["action"] == "dispatch"
    assert result["tier"] == "opus"
    assert result["trigger"]


def test_start_after_cap_reached_at_opus_skips_and_keeps_loop_review(tmp_path):
    """Criterion: prior cap-reached-at-opus -> skip, loop_review unchanged."""
    run_dir = _seed(tmp_path)
    run_state.record_loop_decision(run_dir, "opus", "why", 7, "cap-reached")
    before = run_state._read_run(run_dir)["loop_review"]
    result = start(run_dir, _missing(tmp_path), profile="standard")
    assert result["action"] == "skip"
    assert result["rounds"] == 7
    assert run_state._read_run(run_dir)["loop_review"] == before


def test_start_unreadable_ticket_without_profile_fails_safe_to_opus(tmp_path):
    """Criterion: unreadable ticket, no --profile -> opus, FAILSAFE: trigger."""
    result = start(_seed(tmp_path), _missing(tmp_path))
    assert result["tier"] == "opus"
    assert result["trigger"].startswith("FAILSAFE:")
    assert result["trigger"] == PROFILE_FAILSAFE_TRIGGER


def test_report_converged_stops_with_success(tmp_path):
    """Criterion: report converged -> stop/success."""
    run_dir = _seed(tmp_path)
    result = report(run_dir, "sonnet", "converged", 2)
    assert result["action"] == "stop"
    assert result["outcome"] == "converged"
    assert run_state._read_run(run_dir)["phase_state"]["phase5"] == "success"


def test_report_cap_reached_at_sonnet_dispatches_opus(tmp_path):
    """Criterion: report cap-reached at sonnet -> dispatch opus."""
    result = report(_seed(tmp_path), "sonnet", "cap-reached", 5)
    assert result["action"] == "dispatch"
    assert result["tier"] == "opus"


def test_report_cap_reached_at_opus_stops(tmp_path):
    """Criterion: report cap-reached at opus -> stop."""
    result = report(_seed(tmp_path), "opus", "cap-reached", 5)
    assert result["action"] == "stop"
    assert result["outcome"] == "cap-reached"


def test_report_no_report_stops_aborted(tmp_path):
    """Criterion: report no-report -> stop with outcome aborted and no_report true."""
    result = report(_seed(tmp_path), "sonnet", "no-report", 0)
    assert result["action"] == "stop"
    assert result["outcome"] == "aborted"
    assert result["no_report"] is True


def test_report_rounds_are_sanitised(tmp_path):
    """Criterion: rounds 'abc' -> 0 and 99 -> 5."""
    assert report(_seed(tmp_path / "a"), "sonnet", "converged", "abc")["rounds"] == 0
    assert report(_seed(tmp_path / "b"), "sonnet", "converged", 99)["rounds"] == 5


def test_report_sums_rounds_across_reports(tmp_path):
    """Criterion: totals summed across two reports."""
    run_dir = _seed(tmp_path)
    report(run_dir, "sonnet", "cap-reached", 5)
    result = report(run_dir, "opus", "converged", 2)
    assert result["rounds"] == 7


def test_terminal_report_writes_same_loop_review_as_record_loop_decision(tmp_path):
    """Criterion: terminal report loop_review matches record-loop-decision."""
    a, b = _seed(tmp_path / "a"), _seed(tmp_path / "b")
    report(a, "opus", "converged", 3, "why")
    run_state.record_loop_decision(b, "opus", "why", 3, "converged")
    expected = run_state._read_run(b)["loop_review"]
    assert run_state._read_run(a)["loop_review"] == expected
