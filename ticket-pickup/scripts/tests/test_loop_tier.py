import json
import pathlib
import subprocess
import sys
from typing import Any

import pytest
import run_state
from loop_tier import (
    DEFAULT_TIER,
    ESCALATED_TIER,
    PROFILE_FAILSAFE_TRIGGER,
    ROUND_CAP,
    decide_escalation,
    initial_tier,
    report,
    start,
)


def test_initial_tier_standard_profile_starts_at_default_tier() -> None:
    result = initial_tier("standard")
    assert result == {"tier": DEFAULT_TIER, "trigger": None}


def test_initial_tier_data_security_profile_starts_escalated() -> None:
    result = initial_tier("data-security")
    assert result["tier"] == ESCALATED_TIER
    assert "data-security" in result["trigger"]


def test_initial_tier_cross_service_profile_starts_escalated() -> None:
    result = initial_tier("cross-service")
    assert result["tier"] == ESCALATED_TIER


def test_initial_tier_architecture_profile_starts_escalated() -> None:
    result = initial_tier("architecture")
    assert result["tier"] == ESCALATED_TIER


def test_initial_tier_unknown_profile_falls_back_to_default() -> None:
    """An unrecognized profile string is treated like `standard` — not a
    reason to fail safe upward. Only classify_profile.py's own fail-safe
    (script missing/unparseable) escalates; that happens in SKILL.md, not
    here, since this function only ever sees an already-classified string."""
    result = initial_tier("bogus-profile")
    assert result["tier"] == DEFAULT_TIER


def test_decide_escalation_no_escalation_needed_stays_reported_as_final() -> None:
    """decide_escalation is only ever called when the loop already hit its
    round cap — there is no "keep going" answer. From the default tier, the
    only next step is to escalate."""
    result = decide_escalation(DEFAULT_TIER)
    assert result["escalate"] is True
    assert result["tier"] == ESCALATED_TIER
    assert str(ROUND_CAP) in result["trigger"]
    assert DEFAULT_TIER in result["trigger"]


def test_decide_escalation_triggered_from_default_tier() -> None:
    result = decide_escalation(DEFAULT_TIER)
    assert result == {
        "escalate": True,
        "tier": ESCALATED_TIER,
        "trigger": (
            f"round cap ({ROUND_CAP}) reached without convergence at {DEFAULT_TIER}"
        ),
    }


def test_decide_escalation_cap_reached_at_escalated_tier_is_terminal() -> None:
    """Opus (the escalated tier) has nowhere higher to go — a second
    cap-reached is a hard stop, not another escalation."""
    result = decide_escalation(ESCALATED_TIER)
    assert result == {"escalate": False, "tier": None, "trigger": None}


def test_decide_escalation_invalid_tier_treated_as_terminal() -> None:
    """An unrecognized current_tier string is treated the same as an
    already-escalated tier — this function only ever receives a tier string
    loop_tier.py itself produced earlier in the same run, so an unrecognized
    value fails quiet rather than raising."""
    result = decide_escalation("bogus-tier")
    assert result == {"escalate": False, "tier": None, "trigger": None}


def _run_cli(
    tmp_path: pathlib.Path, args: list[str]
) -> subprocess.CompletedProcess[str]:
    script = pathlib.Path(__file__).parent.parent / "loop_tier.py"
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )


def test_cli_initial_tier_standard(tmp_path: pathlib.Path) -> None:
    result = _run_cli(tmp_path, ["initial-tier", "--profile", "standard"])
    assert result.returncode == 0, result.stdout + result.stderr
    output = json.loads(result.stdout)
    assert output["tier"] == DEFAULT_TIER
    assert output["trigger"] is None


def test_cli_initial_tier_elevated_profile(tmp_path: pathlib.Path) -> None:
    result = _run_cli(tmp_path, ["initial-tier", "--profile", "architecture"])
    assert result.returncode == 0, result.stdout + result.stderr
    output = json.loads(result.stdout)
    assert output["tier"] == ESCALATED_TIER


def test_cli_escalate_from_default(tmp_path: pathlib.Path) -> None:
    result = _run_cli(tmp_path, ["escalate", "--current-tier", DEFAULT_TIER])
    assert result.returncode == 0, result.stdout + result.stderr
    output = json.loads(result.stdout)
    assert output["escalate"] is True
    assert output["tier"] == ESCALATED_TIER


def test_cli_escalate_from_escalated_is_terminal(tmp_path: pathlib.Path) -> None:
    result = _run_cli(tmp_path, ["escalate", "--current-tier", ESCALATED_TIER])
    assert result.returncode == 0, result.stdout + result.stderr
    output = json.loads(result.stdout)
    assert output["escalate"] is False


def _seed(tmp_path: pathlib.Path, **extra: Any) -> None:
    run_state.init_run(str(tmp_path), "ticket-pickup", 1, None, "sha")
    if extra:
        rec = run_state._read_run(str(tmp_path))
        rec.update(extra)
        run_state._write_run(str(tmp_path), rec)


def _read(tmp_path: pathlib.Path) -> dict[str, Any]:
    return run_state._read_run(str(tmp_path))


def test_start_standard_profile_dispatches_sonnet(tmp_path: pathlib.Path) -> None:
    _seed(tmp_path)
    t = tmp_path / "t.md"
    t.write_text("tiny typo fix in readme")
    out = start(str(tmp_path), str(t))
    assert out["action"] == "dispatch"
    assert out["tier"] == DEFAULT_TIER
    assert out["trigger"] is None
    assert out["round_cap"] == ROUND_CAP
    assert out["profile"] == "standard"
    assert _read(tmp_path)["phase_state"]["phase5"] == "started"


def test_start_risk_profile_dispatches_opus_with_trigger(
    tmp_path: pathlib.Path,
) -> None:
    _seed(tmp_path)
    out = start(str(tmp_path), str(tmp_path / "missing.md"), profile="data-security")
    assert out["tier"] == ESCALATED_TIER
    assert "data-security" in out["trigger"]


def test_start_prior_cap_reached_at_opus_skips(tmp_path: pathlib.Path) -> None:
    lr = {"tier": "opus", "trigger": "x", "rounds": 7, "outcome": "cap-reached"}
    _seed(tmp_path, loop_review=lr)
    out = start(str(tmp_path), str(tmp_path / "t.md"))
    assert out == {
        "action": "skip",
        "tier": "opus",
        "rounds": 7,
        "trigger": "x",
        "outcome": "cap-reached",
    }
    rec = _read(tmp_path)
    assert rec["loop_review"] == lr
    assert rec["phase_state"]["phase5"] == "failure"


def test_start_unreadable_ticket_no_profile_failsafe(tmp_path: pathlib.Path) -> None:
    _seed(tmp_path)
    out = start(str(tmp_path), str(tmp_path / "missing.md"))
    assert out["tier"] == ESCALATED_TIER
    assert out["trigger"] == PROFILE_FAILSAFE_TRIGGER


def test_start_resets_round_total(tmp_path: pathlib.Path) -> None:
    _seed(tmp_path, loop_rounds=4)
    start(str(tmp_path), str(tmp_path / "x.md"), profile="standard")
    assert _read(tmp_path)["loop_rounds"] == 0


def test_report_converged_stops_success(tmp_path: pathlib.Path) -> None:
    _seed(tmp_path)
    out = report(str(tmp_path), DEFAULT_TIER, "converged", "2")
    assert out == {
        "action": "stop",
        "outcome": "converged",
        "tier": DEFAULT_TIER,
        "rounds": 2,
        "trigger": None,
        "no_report": False,
    }
    assert _read(tmp_path)["phase_state"]["phase5"] == "success"


def test_report_cap_reached_at_sonnet_dispatches_opus(tmp_path: pathlib.Path) -> None:
    _seed(tmp_path)
    out = report(str(tmp_path), DEFAULT_TIER, "cap-reached", "5")
    assert out == {
        "action": "dispatch",
        "tier": ESCALATED_TIER,
        "trigger": decide_escalation(DEFAULT_TIER)["trigger"],
        "round_cap": ROUND_CAP,
    }
    assert "loop_review" not in _read(tmp_path)


def test_report_cap_reached_at_opus_stops(tmp_path: pathlib.Path) -> None:
    _seed(tmp_path)
    out = report(str(tmp_path), ESCALATED_TIER, "cap-reached", "5", trigger="t")
    assert out["action"] == "stop"
    assert out["outcome"] == "cap-reached"
    assert _read(tmp_path)["phase_state"]["phase5"] == "failure"


def test_report_no_report_is_aborted(tmp_path: pathlib.Path) -> None:
    _seed(tmp_path)
    out = report(str(tmp_path), DEFAULT_TIER, "no-report", "1")
    assert out["outcome"] == "aborted"
    assert out["no_report"] is True
    assert _read(tmp_path)["loop_review"]["outcome"] == "aborted"


@pytest.mark.parametrize("raw,expected", [("abc", 0), ("99", ROUND_CAP), ("-3", 0)])
def test_report_clamps_rounds(tmp_path: pathlib.Path, raw: str, expected: int) -> None:
    _seed(tmp_path)
    assert report(str(tmp_path), DEFAULT_TIER, "converged", raw)["rounds"] == expected


def test_report_sums_rounds_across_reports(tmp_path: pathlib.Path) -> None:
    _seed(tmp_path)
    report(str(tmp_path), DEFAULT_TIER, "cap-reached", "5")
    out = report(str(tmp_path), ESCALATED_TIER, "converged", "2", trigger="t")
    assert out["rounds"] == 7


def test_report_loop_review_keys_match_record_loop_decision(
    tmp_path: pathlib.Path,
) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        _seed(d)
    report(str(a), DEFAULT_TIER, "converged", "1")
    run_state.record_loop_decision(str(b), DEFAULT_TIER, None, 1, "converged")
    assert _read(a)["loop_review"] == _read(b)["loop_review"]


def test_cli_start_missing_run_json_failsafe(tmp_path: pathlib.Path) -> None:
    res = _run_cli(
        tmp_path,
        [
            "start",
            "--run-dir",
            str(tmp_path / "nope"),
            "--ticket-file",
            "x",
            "--profile",
            "standard",
        ],
    )
    out = json.loads(res.stdout)
    assert res.returncode == 0
    assert out["action"] == "dispatch"
    assert out["tier"] == ESCALATED_TIER
    assert out["trigger"].startswith("FAILSAFE:")


def test_cli_report_bad_tier_stops_aborted(tmp_path: pathlib.Path) -> None:
    _seed(tmp_path)
    res = _run_cli(
        tmp_path,
        [
            "report",
            "--run-dir",
            str(tmp_path),
            "--tier",
            "bogus",
            "--outcome",
            "converged",
            "--rounds",
            "1",
        ],
    )
    out = json.loads(res.stdout)
    assert res.returncode == 0
    assert out["action"] == "stop"
    assert out["outcome"] == "aborted"
    assert out["rounds"] == 0
    assert out["no_report"] is False
    assert out["error"]
    assert _read(tmp_path)["phase_state"].get("phase5") != "success"


@pytest.mark.parametrize("corrupt", [False, True])
def test_report_unusable_run_json_keeps_decision(
    tmp_path: pathlib.Path, corrupt: bool
) -> None:
    path = tmp_path / "run.json"
    if corrupt:
        path.write_text("{")
    out = report(str(tmp_path), DEFAULT_TIER, "converged", "2")
    assert (out["action"], out["outcome"], out["rounds"]) == ("stop", "converged", 2)
    assert out["error"]
    out = report(str(tmp_path), DEFAULT_TIER, "cap-reached", "5")
    assert (out["action"], out["tier"]) == ("dispatch", ESCALATED_TIER)
    assert out["error"]
    if corrupt:
        assert path.read_text() == "{"
    else:
        assert not path.exists()


def test_report_unrecognised_outcome_is_aborted(tmp_path: pathlib.Path) -> None:
    _seed(tmp_path)
    assert report(str(tmp_path), DEFAULT_TIER, "bogus", "1")["outcome"] == "aborted"


@pytest.mark.parametrize("stored", ["x", True])
def test_report_non_int_stored_total_counts_as_zero(
    tmp_path: pathlib.Path, stored: object
) -> None:
    _seed(tmp_path, loop_rounds=stored)
    assert report(str(tmp_path), DEFAULT_TIER, "converged", "2")["rounds"] == 2


def test_start_profile_given_never_reads_ticket(tmp_path: pathlib.Path) -> None:
    _seed(tmp_path)
    d = tmp_path / "ticket_dir"
    d.mkdir()
    out = start(str(tmp_path), str(d), profile="standard")
    assert out["tier"] == DEFAULT_TIER
    assert out["trigger"] is None


def test_start_classify_error_failsafe_resets_total(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import loop_tier

    _seed(tmp_path, loop_rounds=4)
    monkeypatch.setattr(loop_tier, "classify", lambda *a, **k: 1 / 0)
    t = tmp_path / "t.md"
    t.write_text("x")
    argv = ["start", "--run-dir", str(tmp_path), "--ticket-file", str(t)]
    assert loop_tier.main(argv) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["tier"] == ESCALATED_TIER
    assert out["trigger"].startswith("FAILSAFE:")
    assert _read(tmp_path)["loop_rounds"] == 0
    assert _read(tmp_path)["phase_state"]["phase5"] == "started"


def test_cli_report_converged(tmp_path: pathlib.Path) -> None:
    _seed(tmp_path)
    res = _run_cli(
        tmp_path,
        [
            "report",
            "--run-dir",
            str(tmp_path),
            "--tier",
            DEFAULT_TIER,
            "--outcome",
            "converged",
            "--rounds",
            "3",
        ],
    )
    assert res.returncode == 0
    assert json.loads(res.stdout)["rounds"] == 3


def test_report_records_open_blocking_on_stop(tmp_path: pathlib.Path) -> None:
    _seed(tmp_path)
    report(str(tmp_path), ESCALATED_TIER, "cap-reached", "5", open_blocking=0)
    assert _read(tmp_path)["loop_review"]["open_blocking"] == 0
