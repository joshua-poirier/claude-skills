import json
import pathlib
import subprocess
import sys

from loop_tier import (
    DEFAULT_TIER,
    ESCALATED_TIER,
    ROUND_CAP,
    decide_escalation,
    initial_tier,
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
