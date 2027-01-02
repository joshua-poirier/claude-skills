import hashlib
import json
import os
import pathlib
import subprocess
import sys

import pytest
from run_state import (
    SCHEMA_VERSION,
    current_phase,
    find_resumable_run,
    init_run,
    main,
    record_acceptance,
    record_artifact_hash,
    record_loop_decision,
    record_note,
    record_plan_lint,
    record_scope_drift,
    resume_run,
    update_base_sha,
    update_phase,
)

_BASE_SHA = "abc123"


def _make_aborted_run(
    context_dir: pathlib.Path,
    run_id: str,
    ticket: int | str,
    phase5_status: str = "failure",
) -> pathlib.Path:
    """A run dir in the shape find_resumable_run expects to resume: ticket.md
    and implementation-plan.md written and hashed, then Phase 5 recorded as
    `phase5_status` (default "failure" — a clean abort; pass "started" to
    simulate a hard abort that never reached a terminal status)."""
    run_dir = context_dir / "runs" / run_id
    init_run(
        str(run_dir),
        "ticket-pickup",
        ticket,
        None,
        _BASE_SHA,
        **({"ticket_source": "jira"} if isinstance(ticket, str) else {}),
    )
    ticket_md = context_dir / "ticket.md"
    ticket_md.write_text("ticket body")
    record_artifact_hash(str(run_dir), "ticket.md", str(ticket_md))
    plan_md = context_dir / "implementation-plan.md"
    plan_md.write_text("plan body")
    record_artifact_hash(str(run_dir), "implementation-plan.md", str(plan_md))
    update_phase(str(run_dir), "phase5", phase5_status)
    return run_dir


def test_init_run_writes_run_json_with_all_required_fields(
    tmp_path: pathlib.Path,
) -> None:
    run_dir = tmp_path / "run"
    record = init_run(
        run_dir=str(run_dir),
        source="ticket-pickup",
        ticket=429,
        epic=427,
        base_sha="abc123",
    )
    assert record == {
        "schema_version": SCHEMA_VERSION,
        "source": "ticket-pickup",
        "ticket": 429,
        "epic": 427,
        "base_sha": "abc123",
        "github_repo": None,
        "pr_base": None,
        "flags": [],
        "attempt": 1,
        "phase_state": {},
        "artifact_hashes": {},
    }
    on_disk = json.loads((run_dir / "run.json").read_text())
    assert on_disk == record


def test_init_run_epic_defaults_to_none(tmp_path: pathlib.Path) -> None:
    record = init_run(str(tmp_path / "run"), "ticket-pickup", 429, None, "abc123")
    assert record["epic"] is None


def test_init_run_creates_run_dir_if_missing(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "nested" / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    assert (run_dir / "run.json").exists()


def test_update_phase_sets_status(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    record = update_phase(str(run_dir), "phase1", "success")
    assert record["phase_state"] == {"phase1": "success"}


def test_update_phase_accumulates_across_calls(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    update_phase(str(run_dir), "phase1", "success")
    record = update_phase(str(run_dir), "phase2", "failure")
    assert record["phase_state"] == {"phase1": "success", "phase2": "failure"}


def test_update_phase_overwrites_same_phase(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    update_phase(str(run_dir), "phase5", "failure")
    record = update_phase(str(run_dir), "phase5", "success")
    assert record["phase_state"] == {"phase5": "success"}


def test_update_phase_rejects_invalid_status(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    with pytest.raises(ValueError, match="status"):
        update_phase(str(run_dir), "phase1", "bogus")


def test_update_base_sha_overwrites_value(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    record = update_base_sha(str(run_dir), "def456")
    assert record["base_sha"] == "def456"


def test_update_base_sha_preserves_other_fields(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, 427, "abc123")
    update_phase(str(run_dir), "phase1", "success")
    record = update_base_sha(str(run_dir), "def456")
    assert record["ticket"] == 429
    assert record["epic"] == 427
    assert record["phase_state"] == {"phase1": "success"}


def test_record_artifact_hash_stores_sha256_of_file_contents(
    tmp_path: pathlib.Path,
) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    artifact = tmp_path / "ticket.md"
    artifact.write_text("hello")
    record = record_artifact_hash(str(run_dir), "ticket.md", str(artifact))
    assert (
        record["artifact_hashes"]["ticket.md"] == hashlib.sha256(b"hello").hexdigest()
    )


def test_record_artifact_hash_accumulates_multiple_names(
    tmp_path: pathlib.Path,
) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    a = tmp_path / "ticket.md"
    a.write_text("a")
    b = tmp_path / "implementation-plan.md"
    b.write_text("b")
    record_artifact_hash(str(run_dir), "ticket.md", str(a))
    record = record_artifact_hash(str(run_dir), "implementation-plan.md", str(b))
    assert set(record["artifact_hashes"]) == {"ticket.md", "implementation-plan.md"}


def test_record_artifact_hash_missing_file_raises(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    with pytest.raises(FileNotFoundError):
        record_artifact_hash(str(run_dir), "ticket.md", str(tmp_path / "missing.md"))


def test_find_resumable_run_returns_none_when_runs_dir_missing(
    tmp_path: pathlib.Path,
) -> None:
    assert find_resumable_run(str(tmp_path), 429, _BASE_SHA) is None


def test_find_resumable_run_finds_aborted_run_for_matching_ticket(
    tmp_path: pathlib.Path,
) -> None:
    run_dir = _make_aborted_run(tmp_path, "20260101T000000Z-ticket-429-1", 429)
    found = find_resumable_run(str(tmp_path), 429, _BASE_SHA)
    assert found is not None
    assert found["run_dir"] == str(run_dir)
    assert found["ticket"] == 429


def test_find_resumable_run_resumable_when_phase5_started_not_just_failure(
    tmp_path: pathlib.Path,
) -> None:
    """A hard abort (crash/context-limit/interrupt) only ever leaves phase5
    as "started" — the process dies before the terminal update_phase call
    that would write "failure". This must still be resumable."""
    run_dir = _make_aborted_run(
        tmp_path, "20260101T000000Z-ticket-429-1", 429, phase5_status="started"
    )
    found = find_resumable_run(str(tmp_path), 429, _BASE_SHA)
    assert found is not None
    assert found["run_dir"] == str(run_dir)


def test_find_resumable_run_ignores_unrelated_ticket(tmp_path: pathlib.Path) -> None:
    _make_aborted_run(tmp_path, "20260101T000000Z-ticket-999-1", 999)
    assert find_resumable_run(str(tmp_path), 429, _BASE_SHA) is None


def test_find_resumable_run_ignores_run_that_did_not_abort_at_phase5(
    tmp_path: pathlib.Path,
) -> None:
    run_dir = tmp_path / "runs" / "20260101T000000Z-ticket-429-1"
    init_run(str(run_dir), "ticket-pickup", 429, None, _BASE_SHA)
    update_phase(str(run_dir), "phase1", "success")
    assert find_resumable_run(str(tmp_path), 429, _BASE_SHA) is None


def test_find_resumable_run_picks_the_most_recent_candidate(
    tmp_path: pathlib.Path,
) -> None:
    _make_aborted_run(tmp_path, "20260101T000000Z-ticket-429-1", 429)
    newer = _make_aborted_run(tmp_path, "20260102T000000Z-ticket-429-2", 429)
    found = find_resumable_run(str(tmp_path), 429, _BASE_SHA)
    assert found["run_dir"] == str(newer)


def test_find_resumable_run_ignores_corrupt_run_json(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "runs" / "20260101T000000Z-ticket-429-1"
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text("{not json")
    assert find_resumable_run(str(tmp_path), 429, _BASE_SHA) is None
    assert run_dir.exists()  # left in place, never moved or deleted


def test_find_resumable_run_ignores_schema_version_mismatch(
    tmp_path: pathlib.Path,
) -> None:
    run_dir = tmp_path / "runs" / "20260101T000000Z-ticket-429-1"
    init_run(str(run_dir), "ticket-pickup", 429, None, _BASE_SHA)
    data = json.loads((run_dir / "run.json").read_text())
    data["schema_version"] = 999
    (run_dir / "run.json").write_text(json.dumps(data))
    assert find_resumable_run(str(tmp_path), 429, _BASE_SHA) is None
    assert run_dir.exists()


def test_find_resumable_run_schema_mismatch_on_other_ticket_leaves_it_untouched(
    tmp_path: pathlib.Path,
) -> None:
    """Regression: the ticket check must run before the schema-version check.
    A schema bump must not cause an unrelated ticket's run dir to even be
    evaluated for staleness by this invocation."""
    run_dir = tmp_path / "runs" / "20260101T000000Z-ticket-999-1"
    init_run(str(run_dir), "ticket-pickup", 999, None, _BASE_SHA)
    data = json.loads((run_dir / "run.json").read_text())
    data["schema_version"] = 999
    (run_dir / "run.json").write_text(json.dumps(data))
    assert find_resumable_run(str(tmp_path), 429, _BASE_SHA) is None
    assert run_dir.exists()


def test_find_resumable_run_ignores_when_artifact_changed_since(
    tmp_path: pathlib.Path,
) -> None:
    run_dir = _make_aborted_run(tmp_path, "20260101T000000Z-ticket-429-1", 429)
    (tmp_path / "ticket.md").write_text("a different ticket body now")
    assert find_resumable_run(str(tmp_path), 429, _BASE_SHA) is None
    assert run_dir.exists()


def test_find_resumable_run_ignores_base_sha_mismatch(tmp_path: pathlib.Path) -> None:
    run_dir = _make_aborted_run(tmp_path, "20260101T000000Z-ticket-429-1", 429)
    assert find_resumable_run(str(tmp_path), 429, "a-different-sha") is None
    assert run_dir.exists()


def test_find_resumable_run_rejects_empty_artifact_hashes(
    tmp_path: pathlib.Path,
) -> None:
    """A run whose artifact-hash recording silently failed (record-artifact-
    hash is best-effort) must not be treated as resumable just because it has
    no hashes to contradict — an empty map must not vacuously pass."""
    run_dir = tmp_path / "runs" / "20260101T000000Z-ticket-429-1"
    init_run(str(run_dir), "ticket-pickup", 429, None, _BASE_SHA)
    update_phase(str(run_dir), "phase5", "failure")
    assert find_resumable_run(str(tmp_path), 429, _BASE_SHA) is None
    assert run_dir.exists()


def test_find_resumable_run_rejects_partial_artifact_hashes(
    tmp_path: pathlib.Path,
) -> None:
    run_dir = tmp_path / "runs" / "20260101T000000Z-ticket-429-1"
    init_run(str(run_dir), "ticket-pickup", 429, None, _BASE_SHA)
    ticket_md = tmp_path / "ticket.md"
    ticket_md.write_text("ticket body")
    record_artifact_hash(str(run_dir), "ticket.md", str(ticket_md))
    # implementation-plan.md was never hashed (e.g. Phase 2 aborted before
    # the record-artifact-hash call, or that call itself failed).
    update_phase(str(run_dir), "phase5", "failure")
    assert find_resumable_run(str(tmp_path), 429, _BASE_SHA) is None
    assert run_dir.exists()


def _run_cli(
    tmp_path: pathlib.Path, args: list[str]
) -> subprocess.CompletedProcess[str]:
    script = pathlib.Path(__file__).parent.parent / "run_state.py"
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )


def test_cli_init_exits_0_and_prints_record(tmp_path: pathlib.Path) -> None:
    result = _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "run",
            "--source",
            "ticket-pickup",
            "--ticket",
            "429",
            "--base-sha",
            "abc123",
        ],
    )
    assert result.returncode == 0, result.stdout + result.stderr
    record = json.loads(result.stdout)
    assert record["ticket"] == 429
    assert record["epic"] is None


def test_cli_init_with_epic(tmp_path: pathlib.Path) -> None:
    result = _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "run",
            "--source",
            "ticket-pickup",
            "--ticket",
            "429",
            "--epic",
            "427",
            "--base-sha",
            "abc123",
        ],
    )
    assert json.loads(result.stdout)["epic"] == 427


def test_cli_update_phase(tmp_path: pathlib.Path) -> None:
    _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "run",
            "--source",
            "s",
            "--ticket",
            "1",
            "--base-sha",
            "x",
        ],
    )
    result = _run_cli(
        tmp_path,
        [
            "update-phase",
            "--run-dir",
            "run",
            "--phase",
            "phase1",
            "--status",
            "success",
        ],
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["phase_state"] == {"phase1": "success"}


def test_cli_update_phase_invalid_status_fails_soft(tmp_path: pathlib.Path) -> None:
    _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "run",
            "--source",
            "s",
            "--ticket",
            "1",
            "--base-sha",
            "x",
        ],
    )
    result = _run_cli(
        tmp_path,
        ["update-phase", "--run-dir", "run", "--phase", "phase1", "--status", "bogus"],
    )
    assert result.returncode == 0
    outcome = json.loads(result.stdout)
    assert outcome["status"] == "warning"


def test_cli_update_base_sha(tmp_path: pathlib.Path) -> None:
    _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "run",
            "--source",
            "s",
            "--ticket",
            "1",
            "--base-sha",
            "x",
        ],
    )
    result = _run_cli(
        tmp_path, ["update-base-sha", "--run-dir", "run", "--base-sha", "y"]
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["base_sha"] == "y"


def test_find_resumable_run_matches_refreshed_base_sha_not_init_time_one(
    tmp_path: pathlib.Path,
) -> None:
    """Regression: init_run captures base_sha at Step-3 time, but Phase 3/4
    commits move HEAD before Phase 5 ever runs. The orchestrator must
    refresh base_sha via update_base_sha right before Phase 5 dispatches,
    so a later find-resumable call (comparing against HEAD at resume time)
    can actually match — comparing against the stale init-time SHA would
    (almost) never succeed."""
    run_dir = _make_aborted_run(tmp_path, "20260101T000000Z-ticket-429-1", 429)
    # _make_aborted_run left base_sha at its init-time value (_BASE_SHA).
    # Simulate Phase 3/4 having moved HEAD before Phase 5 started, and the
    # orchestrator refreshing base_sha immediately before dispatch.
    update_base_sha(str(run_dir), "phase5-start-sha")
    assert find_resumable_run(str(tmp_path), 429, _BASE_SHA) is None
    found = find_resumable_run(str(tmp_path), 429, "phase5-start-sha")
    assert found is not None
    assert found["run_dir"] == str(run_dir)


def test_cli_record_artifact_hash(tmp_path: pathlib.Path) -> None:
    _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "run",
            "--source",
            "s",
            "--ticket",
            "1",
            "--base-sha",
            "x",
        ],
    )
    (tmp_path / "ticket.md").write_text("hi")
    result = _run_cli(
        tmp_path,
        [
            "record-artifact-hash",
            "--run-dir",
            "run",
            "--name",
            "ticket.md",
            "--path",
            "ticket.md",
        ],
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ticket.md" in json.loads(result.stdout)["artifact_hashes"]


def test_cli_find_resumable_none(tmp_path: pathlib.Path) -> None:
    result = _run_cli(
        tmp_path,
        ["find-resumable", "--context-dir", ".", "--ticket", "429", "--base-sha", "x"],
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout) == {"resumable": False}


def test_cli_find_resumable_found(tmp_path: pathlib.Path) -> None:
    _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "runs/r1",
            "--source",
            "s",
            "--ticket",
            "429",
            "--base-sha",
            "x",
        ],
    )
    (tmp_path / "ticket.md").write_text("hi")
    _run_cli(
        tmp_path,
        [
            "record-artifact-hash",
            "--run-dir",
            "runs/r1",
            "--name",
            "ticket.md",
            "--path",
            "ticket.md",
        ],
    )
    (tmp_path / "implementation-plan.md").write_text("plan")
    _run_cli(
        tmp_path,
        [
            "record-artifact-hash",
            "--run-dir",
            "runs/r1",
            "--name",
            "implementation-plan.md",
            "--path",
            "implementation-plan.md",
        ],
    )
    _run_cli(
        tmp_path,
        [
            "update-phase",
            "--run-dir",
            "runs/r1",
            "--phase",
            "phase5",
            "--status",
            "failure",
        ],
    )
    result = _run_cli(
        tmp_path,
        ["find-resumable", "--context-dir", ".", "--ticket", "429", "--base-sha", "x"],
    )
    outcome = json.loads(result.stdout)
    assert outcome["resumable"] is True
    assert outcome["ticket"] == 429


def test_record_loop_decision_stores_all_fields(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    record = record_loop_decision(
        str(run_dir),
        tier="opus",
        trigger="round cap (5) reached without convergence at sonnet",
        rounds=7,
        outcome="converged",
    )
    assert record["loop_review"] == {
        "tier": "opus",
        "trigger": "round cap (5) reached without convergence at sonnet",
        "rounds": 7,
        "outcome": "converged",
    }


def test_record_loop_decision_trigger_none_when_no_escalation(
    tmp_path: pathlib.Path,
) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    record = record_loop_decision(
        str(run_dir), tier="sonnet", trigger=None, rounds=2, outcome="converged"
    )
    assert record["loop_review"]["trigger"] is None


def test_record_loop_decision_cap_reached_outcome(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    record = record_loop_decision(
        str(run_dir), tier="opus", trigger=None, rounds=5, outcome="cap-reached"
    )
    assert record["loop_review"]["outcome"] == "cap-reached"


def test_record_loop_decision_aborted_outcome(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    record = record_loop_decision(
        str(run_dir), tier="sonnet", trigger=None, rounds=1, outcome="aborted"
    )
    assert record["loop_review"]["outcome"] == "aborted"


def test_record_loop_decision_rejects_invalid_outcome(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    with pytest.raises(ValueError, match="outcome"):
        record_loop_decision(
            str(run_dir), tier="sonnet", trigger=None, rounds=1, outcome="bogus"
        )


def test_record_loop_decision_rejects_invalid_tier(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, None, "abc123")
    with pytest.raises(ValueError, match="tier"):
        record_loop_decision(
            str(run_dir), tier="bogus", trigger=None, rounds=1, outcome="converged"
        )


def test_record_loop_decision_preserves_other_fields(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 429, 427, "abc123")
    update_phase(str(run_dir), "phase1", "success")
    record = record_loop_decision(
        str(run_dir), tier="sonnet", trigger=None, rounds=1, outcome="converged"
    )
    assert record["ticket"] == 429
    assert record["phase_state"] == {"phase1": "success"}


def test_cli_record_loop_decision(tmp_path: pathlib.Path) -> None:
    _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "run",
            "--source",
            "s",
            "--ticket",
            "1",
            "--base-sha",
            "x",
        ],
    )
    result = _run_cli(
        tmp_path,
        [
            "record-loop-decision",
            "--run-dir",
            "run",
            "--tier",
            "opus",
            "--trigger",
            "round cap (5) reached without convergence at sonnet",
            "--rounds",
            "7",
            "--outcome",
            "converged",
        ],
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["loop_review"]["tier"] == "opus"


def test_cli_record_loop_decision_omitted_trigger_defaults_to_none(
    tmp_path: pathlib.Path,
) -> None:
    _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "run",
            "--source",
            "s",
            "--ticket",
            "1",
            "--base-sha",
            "x",
        ],
    )
    result = _run_cli(
        tmp_path,
        [
            "record-loop-decision",
            "--run-dir",
            "run",
            "--tier",
            "sonnet",
            "--rounds",
            "2",
            "--outcome",
            "converged",
        ],
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["loop_review"]["trigger"] is None


def test_cli_record_loop_decision_invalid_outcome_fails_soft(
    tmp_path: pathlib.Path,
) -> None:
    _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "run",
            "--source",
            "s",
            "--ticket",
            "1",
            "--base-sha",
            "x",
        ],
    )
    result = _run_cli(
        tmp_path,
        [
            "record-loop-decision",
            "--run-dir",
            "run",
            "--tier",
            "sonnet",
            "--rounds",
            "2",
            "--outcome",
            "bogus",
        ],
    )
    assert result.returncode == 0
    assert json.loads(result.stdout)["status"] == "warning"


def test_record_scope_drift_stores_count_and_preserves_phase_state(
    tmp_path: pathlib.Path,
) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 521, 517, "abc123")
    update_phase(str(run_dir), "phase6", "success")
    record = record_scope_drift(str(run_dir), 3)
    assert record["scope_drift"] == {"undeclared": 3}
    assert record["phase_state"] == {"phase6": "success"}


def test_cli_record_scope_drift(tmp_path: pathlib.Path) -> None:
    _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "run",
            "--source",
            "s",
            "--ticket",
            "1",
            "--base-sha",
            "x",
        ],
    )
    result = _run_cli(
        tmp_path, ["record-scope-drift", "--run-dir", "run", "--undeclared", "2"]
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["scope_drift"] == {"undeclared": 2}


def test_record_plan_lint_stores_count_and_leaves_phase_state(
    tmp_path: pathlib.Path,
) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 523, 517, "abc123")
    update_phase(str(run_dir), "phase1", "success")
    record = record_plan_lint(str(run_dir), 2)
    assert record["plan_lint"] == {"findings": 2}
    assert record["phase_state"] == {"phase1": "success"}
    assert record["ticket"] == 523
    assert record_plan_lint(str(run_dir), 0)["plan_lint"] == {"findings": 0}


def test_record_plan_lint_rejects_negative_count(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 523, None, "abc123")
    with pytest.raises(ValueError):
        record_plan_lint(str(run_dir), -1)


def test_cli_record_plan_lint(tmp_path: pathlib.Path) -> None:
    _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "run",
            "--source",
            "s",
            "--ticket",
            "1",
            "--base-sha",
            "x",
        ],
    )
    result = _run_cli(
        tmp_path, ["record-plan-lint", "--run-dir", "run", "--findings", "2"]
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["plan_lint"] == {"findings": 2}


def test_cli_record_plan_lint_missing_run_json_fails_without_creating_it(
    tmp_path: pathlib.Path,
) -> None:
    result = _run_cli(
        tmp_path, ["record-plan-lint", "--run-dir", "run", "--findings", "1"]
    )
    assert result.returncode == 0
    assert json.loads(result.stdout)["status"] == "warning"
    assert not (tmp_path / "run" / "run.json").exists()


def test_record_acceptance_keeps_phase6(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 520, None, _BASE_SHA)
    update_phase(str(run_dir), "phase6", "success")
    argv = [
        "record-acceptance",
        "--run-dir",
        str(run_dir),
        "--met",
        "3",
        "--verified-met",
        "2",
    ]
    assert main(argv) == 0
    record = json.loads((run_dir / "run.json").read_text())
    assert record["acceptance"] == {"met": 3, "verified_met": 2}
    assert record["phase_state"]["phase6"] == "success"


def test_record_acceptance_rejects_verified_above_met(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    init_run(str(run_dir), "ticket-pickup", 520, None, _BASE_SHA)
    with pytest.raises(ValueError, match="verified_met"):
        record_acceptance(str(run_dir), met=1, verified_met=2)


def test_update_phase_missing_run_dir_warns(tmp_path: pathlib.Path) -> None:
    result = _run_cli(
        tmp_path,
        ["update-phase", "--run-dir", "does-not-exist", "--phase", "phase1"]
        + ["--status", "success"],
    )
    assert result.returncode == 0
    assert json.loads(result.stdout)["status"] == "warning"


def test_usage_error_warns_for_mutating_and_fails_for_read_only(
    tmp_path: pathlib.Path,
) -> None:
    result = _run_cli(tmp_path, ["update-phase", "--run-dir", "run"])
    assert result.returncode == 0
    assert json.loads(result.stdout)["status"] == "warning"
    assert _run_cli(tmp_path, ["find-resumable"]).returncode == 2


def _init(tmp_path: pathlib.Path) -> str:
    run_dir = str(tmp_path / "run")
    init_run(run_dir, "ticket-pickup", 7, None, _BASE_SHA)
    return run_dir


def _notes(run_dir: str) -> dict[str, object]:
    return json.loads((pathlib.Path(run_dir) / "run.json").read_text())["notes"]


def test_record_note_allowed_key(tmp_path: pathlib.Path) -> None:
    d = _init(tmp_path)
    update_phase(d, "phase6", "success")
    record = record_note(d, "web_check", "PASS")
    assert _notes(d)["web_check"] == "PASS"
    assert record["phase_state"] == {"phase6": "success"}


@pytest.mark.parametrize("key", ["plan_estimate_loc", "final_diff_loc", "size_over"])
def test_record_note_size_keys(tmp_path: pathlib.Path, key: str) -> None:
    d = _init(tmp_path)
    record_note(d, key, "1")
    assert _notes(d)[key] == "1"


def test_record_note_warning_appends(tmp_path: pathlib.Path) -> None:
    d = _init(tmp_path)
    record_note(d, "warning", "a")
    record_note(d, "warning", "b")
    assert _notes(d)["warning"] == ["a", "b"]


def test_record_note_warning_records_attempt(tmp_path: pathlib.Path) -> None:
    d = _init(tmp_path)
    record_note(d, "warning", "a")
    resume_run(d, None, None)
    record_note(d, "warning", "b")
    assert _notes(d)["warning"] == ["a", "b"]
    assert _notes(d)["warning_attempt"] == [1, 2]


def test_record_note_warning_pads_legacy_warnings_as_attempt_1(
    tmp_path: pathlib.Path,
) -> None:
    d = _init(tmp_path)
    path = pathlib.Path(d) / "run.json"
    legacy = json.loads(path.read_text())
    del legacy["attempt"]
    legacy["notes"] = {"warning": ["old1", "old2"]}
    path.write_text(json.dumps(legacy))
    resume_run(d, None, None)
    record_note(d, "warning", "new")
    assert _notes(d)["warning_attempt"] == [1, 1, 2]


def test_resume_run_reports_and_adopts_changed_pr_base_and_flags(
    tmp_path: pathlib.Path,
) -> None:
    d = str(tmp_path / "run")
    init_run(
        d, "ticket-pickup", 1, None, _BASE_SHA, None, "origin/main", ["allow-large"]
    )
    result = resume_run(d, "origin/other", ["skip-web-check"])
    assert result["attempt"] == 2
    assert result["report"] == (
        "Resume: pr_base 'origin/main' -> 'origin/other'; "
        "flags +skip-web-check -allow-large (using the new values)"
    )
    on_disk = json.loads((pathlib.Path(d) / "run.json").read_text())
    assert on_disk["pr_base"] == "origin/other"
    assert on_disk["flags"] == ["skip-web-check"]
    assert "report" not in on_disk


def test_resume_run_unchanged_values_report_nothing(tmp_path: pathlib.Path) -> None:
    d = str(tmp_path / "run")
    init_run(d, "ticket-pickup", 1, None, _BASE_SHA, None, "origin/main", ["a", "b"])
    result = resume_run(d, "origin/main", ["b", "a"])
    assert result["report"] is None
    assert result["attempt"] == 2


def test_resume_run_loads_run_json_written_before_attempt_existed(
    tmp_path: pathlib.Path,
) -> None:
    d = _init(tmp_path)
    path = pathlib.Path(d) / "run.json"
    legacy = json.loads(path.read_text())
    for key in ("attempt", "pr_base", "flags", "github_repo"):
        del legacy[key]
    path.write_text(json.dumps(legacy))
    result = resume_run(d, "origin/main", ["skip-web-check"])
    assert result["attempt"] == 2
    assert result["pr_base"] == "origin/main"
    assert result["flags"] == ["skip-web-check"]
    assert result["phase_state"] == legacy["phase_state"]


def test_resume_run_after_clean_phase5_abort_reruns_phase5(
    tmp_path: pathlib.Path,
) -> None:
    d = _init(tmp_path)
    for phase in ("phase1", "phase2", "phase3archive", "phase4", "phase6"):
        update_phase(d, phase, "success")
    update_phase(d, "phase5", "failure")
    path = pathlib.Path(d) / "run.json"
    record = json.loads(path.read_text())
    record["runner"] = {
        "loop": {"round": 1},
        "copilot": {"head_sha": "abc", "step": "triage"},
        "steps": {"archive": "success", "scope_drift": "none", "acceptance": "success"},
    }
    path.write_text(json.dumps(record))
    assert current_phase(d)["next"] == "summary"
    resume_run(d, None, None)
    assert current_phase(d)["next"] == "phase5"
    runner = json.loads(path.read_text())["runner"]
    assert "loop" not in runner
    assert "copilot" not in runner
    assert runner["steps"] == {"archive": "success", "scope_drift": "none"}


def test_resume_run_refuses_while_runner_alive(tmp_path: pathlib.Path) -> None:
    d = _init(tmp_path)
    update_phase(d, "phase5", "failure")
    path = pathlib.Path(d) / "run.json"
    record = json.loads(path.read_text())
    record["runner"] = {"pid": os.getpid(), "steps": {"acceptance": "started"}}
    path.write_text(json.dumps(record))
    with pytest.raises(RuntimeError, match="runner-active"):
        resume_run(d, None, None)
    assert json.loads(path.read_text()) == record


def test_cli_resume_prints_report(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    d = _init(tmp_path)
    assert main(["resume", "--run-dir", d, "--pr-base", "origin/x", "--flag", "f"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["attempt"] == 2
    assert "pr_base None -> 'origin/x'" in out["report"]


def test_record_note_rejects_unknown_key(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    d = _init(tmp_path)
    with pytest.raises(ValueError):
        record_note(d, "bogus", "x")
    assert main(["record-note", "--run-dir", d, "--key", "bogus", "--value", "x"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "warning"


def test_record_note_rejects_bad_variant(tmp_path: pathlib.Path) -> None:
    d = _init(tmp_path)
    with pytest.raises(ValueError):
        record_note(d, "variant", "other")


def test_record_note_no_run_json_warns(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [
        "record-note",
        "--run-dir",
        str(tmp_path),
        "--key",
        "profile",
        "--value",
        "x",
    ]
    assert main(argv) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "warning"


def test_record_note_leading_dash_value(tmp_path: pathlib.Path) -> None:
    d = _init(tmp_path)
    assert (
        main(["record-note", "--run-dir", d, "--key", "rationale", "--value=-x"]) == 0
    )
    assert _notes(d)["rationale"] == "-x"


def test_record_note_caps_long_values(tmp_path: pathlib.Path) -> None:
    d = _init(tmp_path)
    record = record_note(d, "rationale", "x" * 2000)
    assert len(record["notes"]["rationale"]) == 500


def test_record_note_value_file(tmp_path: pathlib.Path) -> None:
    d = _init(tmp_path)
    value_file = tmp_path / "value.txt"
    value_file.write_text('skipped: $(rm -rf ~) "quoted"\n')
    argv = ["record-note", "--run-dir", d, "--key", "sibling_2a"]
    assert main([*argv, "--value-file", str(value_file)]) == 0
    assert _notes(d)["sibling_2a"] == 'skipped: $(rm -rf ~) "quoted"'


def test_record_note_value_and_value_file_exclusive(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    d = _init(tmp_path)
    value_file = tmp_path / "value.txt"
    value_file.write_text("x")
    argv = ["record-note", "--run-dir", d, "--key", "profile", "--value", "y"]
    assert main([*argv, "--value-file", str(value_file)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "warning"
    assert "notes" not in json.loads((pathlib.Path(d) / "run.json").read_text())


def test_current_phase_fresh_run_is_phase1(tmp_path: pathlib.Path) -> None:
    init_run(str(tmp_path), "ticket-pickup", 1, None, "sha")
    assert current_phase(str(tmp_path)) == {"next": "phase1", "phase_state": {}}


def test_current_phase_phase5_started(tmp_path: pathlib.Path) -> None:
    init_run(str(tmp_path), "ticket-pickup", 1, None, "sha")
    for p in ("phase1", "phase2", "phase3archive", "phase4"):
        update_phase(str(tmp_path), p, "success")
    update_phase(str(tmp_path), "phase5", "started")
    assert current_phase(str(tmp_path))["next"] == "phase5"


def test_current_phase_all_success_is_summary(tmp_path: pathlib.Path) -> None:
    init_run(str(tmp_path), "ticket-pickup", 1, None, "sha")
    for p in ("phase1", "phase2", "phase3archive", "phase4", "phase5", "phase6"):
        update_phase(str(tmp_path), p, "success")
    assert current_phase(str(tmp_path))["next"] == "summary"


def test_current_phase_archive_failure_still_completes_phase3(
    tmp_path: pathlib.Path,
) -> None:
    init_run(str(tmp_path), "ticket-pickup", 1, None, "sha")
    update_phase(str(tmp_path), "phase1", "success")
    update_phase(str(tmp_path), "phase2", "success")
    update_phase(str(tmp_path), "phase3archive", "failure")
    assert current_phase(str(tmp_path))["next"] == "phase4"


def test_current_phase_missing_phase4_entry_resolves_from_later_phase(
    tmp_path: pathlib.Path,
) -> None:
    init_run(str(tmp_path), "ticket-pickup", 1, None, "sha")
    for p in ("phase1", "phase2", "phase3archive"):
        update_phase(str(tmp_path), p, "success")
    update_phase(str(tmp_path), "phase5", "started")
    assert current_phase(str(tmp_path))["next"] == "phase5"


def test_current_phase_failed_phase2_is_next_and_visible(
    tmp_path: pathlib.Path,
) -> None:
    init_run(str(tmp_path), "ticket-pickup", 1, None, "sha")
    update_phase(str(tmp_path), "phase1", "success")
    update_phase(str(tmp_path), "phase2", "failure")
    out = current_phase(str(tmp_path))
    assert out["next"] == "phase2"
    assert out["phase_state"]["phase2"] == "failure"


def test_current_phase_phase5_failure_continues_to_phase6(
    tmp_path: pathlib.Path,
) -> None:
    init_run(str(tmp_path), "ticket-pickup", 1, None, "sha")
    for p in ("phase1", "phase2", "phase3archive", "phase4"):
        update_phase(str(tmp_path), p, "success")
    update_phase(str(tmp_path), "phase5", "failure")
    assert current_phase(str(tmp_path))["next"] == "phase6"


@pytest.mark.parametrize("variant", ["handed-off", "decomposed-no-handoff", "no-pr"])
def test_current_phase_decompose_variant_is_summary(
    tmp_path: pathlib.Path, variant: str
) -> None:
    init_run(str(tmp_path), "ticket-pickup", 1, None, "sha")
    update_phase(str(tmp_path), "phase1", "success")
    update_phase(str(tmp_path), "phase2", "success")
    record_note(str(tmp_path), "variant", variant)
    assert current_phase(str(tmp_path))["next"] == "summary"


def test_current_phase_no_pr_after_archive_is_summary(tmp_path: pathlib.Path) -> None:
    init_run(str(tmp_path), "ticket-pickup", 1, None, "sha")
    for p in ("phase1", "phase2", "phase3archive"):
        update_phase(str(tmp_path), p, "success")
    record_note(str(tmp_path), "variant", "no-pr")
    assert current_phase(str(tmp_path))["next"] == "summary"


def test_current_phase_cli_missing_run_json_fails(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = main(["current-phase", "--run-dir", str(tmp_path / "nope")])
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc == 1
    assert out["status"] == "failed"


def test_init_cli_records_pr_base_repo_and_flags(tmp_path: pathlib.Path) -> None:
    d = str(tmp_path / "run")
    rc = main(
        [
            "init",
            "--run-dir",
            d,
            "--source",
            "ticket-pickup",
            "--ticket",
            "574",
            "--epic",
            "553",
            "--base-sha",
            "abc",
            "--github-repo",
            "o/r",
            "--pr-base",
            "origin/main",
            "--flag",
            "allow-large",
            "--flag",
            "skip-web-check",
        ]
    )
    run = json.loads((tmp_path / "run" / "run.json").read_text())
    assert rc == 0
    assert run["pr_base"] == "origin/main"
    assert run["github_repo"] == "o/r"
    assert run["flags"] == ["allow-large", "skip-web-check"]


def test_record_loop_decision_stores_open_blocking(tmp_path: pathlib.Path) -> None:
    run_dir = str(tmp_path / "run")
    init_run(run_dir, "ticket-pickup", 429, None, "abc123")
    record = record_loop_decision(
        run_dir, "sonnet", None, 1, "aborted", open_blocking=0
    )
    assert record["loop_review"]["open_blocking"] == 0
    record = record_loop_decision(run_dir, "sonnet", None, 1, "aborted")
    assert "open_blocking" not in record["loop_review"]


def test_cli_init_records_jira_ticket(tmp_path: pathlib.Path) -> None:
    _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "run",
            "--source",
            "ticket-pickup",
            "--ticket",
            "proj-123",
            "--epic",
            "proj-1",
            "--ticket-source",
            "jira",
            "--base-sha",
            "x",
        ],
    )
    data = json.loads((tmp_path / "run" / "run.json").read_text())
    assert (data["ticket"], data["epic"]) == ("PROJ-123", "PROJ-1")
    assert (data["ticket_source"], data["source"]) == ("jira", "ticket-pickup")


def test_cli_find_resumable_matches_jira_key_only(tmp_path: pathlib.Path) -> None:
    _make_aborted_run(tmp_path, "r1", "PROJ-123")

    def found_for(key: str) -> dict[str, object]:
        result = _run_cli(
            tmp_path,
            [
                "find-resumable",
                "--context-dir",
                ".",
                "--ticket",
                key,
                "--ticket-source",
                "jira",
                "--base-sha",
                _BASE_SHA,
            ],
        )
        return json.loads(result.stdout)

    assert found_for("proj-123")["resumable"] is True
    assert found_for("PROJ-12") == {"resumable": False}


def test_github_run_without_ticket_source_resumes(tmp_path: pathlib.Path) -> None:
    run_dir = _make_aborted_run(tmp_path, "r1", 429)
    assert "ticket_source" not in json.loads((run_dir / "run.json").read_text())
    assert find_resumable_run(str(tmp_path), 429, _BASE_SHA) is not None


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["--ticket", "PROJ-123"], "--ticket-source jira"),
        (["--ticket", "429", "--epic", "PROJ-1"], "--ticket-source jira"),
        (["--ticket", "0"], "must be a positive integer, got '0'"),
        (["--ticket", "429", "--ticket-source", "jira"], "expected a key like"),
    ],
)
def test_cli_init_bad_ticket_warns(
    tmp_path: pathlib.Path, args: list[str], expected: str
) -> None:
    result = _run_cli(
        tmp_path,
        [
            "init",
            "--run-dir",
            "run",
            "--source",
            "ticket-pickup",
            "--base-sha",
            "x",
            *args,
        ],
    )
    out = json.loads(result.stdout)
    assert result.returncode == 0 and out["status"] == "warning"
    assert expected in out["error"]
    assert not (tmp_path / "run").exists()


def test_cli_find_resumable_malformed_jira_key_fails(tmp_path: pathlib.Path) -> None:
    result = _run_cli(
        tmp_path,
        [
            "find-resumable",
            "--context-dir",
            ".",
            "--ticket",
            "AB1",
            "--ticket-source",
            "jira",
            "--base-sha",
            "x",
        ],
    )
    assert result.returncode == 1
    assert json.loads(result.stdout)["status"] == "failed"
