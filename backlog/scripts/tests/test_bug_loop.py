"""bug-loop selection, runner hand-off, and stop conditions (#510, #629)."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess  # nosec B404
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import bug_loop
import pytest
from bug_loop import (
    RUNNER,
    BlockerLookupError,
    DirtyTreeError,
    RunnerError,
    RunResult,
    body_blockers,
    in_flight_numbers,
    loop,
    main,
    preflight,
    rank_candidates,
    run_ticket,
    select_next,
    select_ready,
)


def issue(
    number: int, *labels: str, created: str = "2026-01-01T00:00:00Z"
) -> dict[str, Any]:
    return {
        "number": number,
        "createdAt": created,
        "body": "",
        "labels": [{"name": name} for name in ("bug", *labels)],
    }


def fake_out(value: str) -> Callable[..., str]:
    def out(*_args: str) -> str:
        return value

    return out


def ranked(issues: list[dict[str, Any]], **kw: Any) -> list[int]:
    args: dict[str, Any] = {
        "require_independent": False,
        "in_flight": set(),
        "skipped": set(),
    }
    return [i["number"] for i in rank_candidates(issues, **{**args, **kw})]


# --- ranking ---------------------------------------------------------------


def test_priority_order_then_unlabelled_last() -> None:
    issues = [
        issue(1),
        issue(2, "priority: low"),
        issue(3, "priority: critical"),
        issue(4, "priority: medium"),
        issue(5, "priority: high"),
    ]
    assert ranked(issues) == [3, 5, 4, 2, 1]


def test_tie_break_oldest_then_lowest_number() -> None:
    issues = [
        issue(9, "priority: high", created="2026-02-01T00:00:00Z"),
        issue(8, "priority: high", created="2026-01-01T00:00:00Z"),
        issue(7, "priority: high", created="2026-01-01T00:00:00Z"),
    ]
    assert ranked(issues) == [7, 8, 9]


def test_exclusions() -> None:
    issues = [issue(1, "epic"), issue(2, "initiative"), issue(3), issue(4), issue(5)]
    assert ranked(issues, in_flight={3}, skipped={4}) == [5]


def test_not_ready_labels_excluded() -> None:
    issues = [issue(1, "needs-grooming"), issue(2, "open-decision"), issue(3)]
    assert ranked(issues) == [3]


def test_independent_required_only_when_flagged() -> None:
    issues = [issue(1), issue(2, "independent")]
    assert ranked(issues, require_independent=True) == [2]
    assert ranked(issues, require_independent=False) == [1, 2]


def test_in_flight_via_pr_close_pr_head_and_remote_branch() -> None:
    prs = [
        {
            "headRefName": "joshua/ticket-509-x",
            "closingIssuesReferences": [{"number": 7}],
        }
    ]
    found = in_flight_numbers({5, 7, 50, 509, 5090}, prs, ["feature/50-foo"])
    assert found == {7, 50, 509}


def test_body_blockers() -> None:
    assert body_blockers("x\n**Blocked by:** #508 (scaffold)\ny") == [508]
    assert body_blockers("Blocked By: #1, #2") == [1, 2]
    assert body_blockers("nothing here, see #3") == []


# --- selection -------------------------------------------------------------


def patch_gh(
    monkeypatch: pytest.MonkeyPatch,
    issues: list[dict[str, Any]],
    blocked: dict[int, Any],
    labels: list[str] | None = None,
    parents: dict[int, int] | None = None,
) -> None:
    """Canned gh/git output; `blocked[n]` is a list of blockers, or an exception."""

    def gh_json(*args: str) -> Any:
        if args[:2] == ("issue", "list"):
            return issues
        if args[:2] == ("label", "list"):
            return [{"name": n} for n in labels or []]
        if args[:2] == ("pr", "list"):
            return []
        if args[0] == "api" and not args[1].endswith("/blocked_by"):
            parent = (parents or {}).get(int(args[1].split("/")[4]))
            return (
                {"parent_issue_url": f"https://api/o/r/issues/{parent}"}
                if parent
                else {}
            )
        if args[0] == "api":
            result = blocked.get(int(args[1].split("/")[4]), [])
            if isinstance(result, Exception):
                raise result
            return result
        raise AssertionError(args)

    monkeypatch.setattr(bug_loop, "_gh_json", gh_json)
    monkeypatch.setattr(bug_loop, "_out", fake_out(""))


def test_select_next_skips_blocked_and_picks_best(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    issues = [issue(1, "priority: critical"), issue(2, "priority: high"), issue(3)]
    patch_gh(monkeypatch, issues, {1: [{"state": "open"}], 2: [{"state": "closed"}]})
    assert select_next("o/r", set()) == 2
    assert select_next("o/r", {2}) == 3


def test_sub_issue_skipped_when_parent_skipped_or_has_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_gh(
        monkeypatch,
        [issue(851), issue(900), issue(901)],
        {},
        parents={851: 842, 900: 7},
    )
    assert select_ready("o/r", set(), 5, []) == [851, 900, 901]
    assert select_ready("o/r", {842}, 5, []) == [900, 901]
    monkeypatch.setattr(
        bug_loop, "_out", fake_out("sha\trefs/heads/backlog-pickup/842\n")
    )
    assert select_ready("o/r", set(), 5, []) == [900, 901]


def test_select_ready_returns_up_to_count_and_passes_filters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    issues = [issue(1, "priority: low"), issue(2, "priority: high"), issue(3)]
    patch_gh(monkeypatch, issues, {2: [{"state": "open"}]})
    calls: list[tuple[str, ...]] = []
    real = bug_loop._gh_json  # pyright: ignore[reportPrivateUsage]

    def spy(*args: str) -> Any:
        calls.append(args)
        return real(*args)

    monkeypatch.setattr(bug_loop, "_gh_json", spy)
    assert select_ready("o/r", set(), 5, ["--search", "label:x"]) == [1, 3]
    assert select_ready("o/r", set(), 1, []) == [1]
    assert ("--search", "label:x") == calls[0][6:8]


def test_select_next_none_when_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_gh(monkeypatch, [], {})
    assert select_next("o/r", set()) is None


def test_select_next_body_blocker(monkeypatch: pytest.MonkeyPatch) -> None:
    blocked_issue = {**issue(1), "body": "**Blocked by:** #9"}
    patch_gh(monkeypatch, [blocked_issue, issue(2)], {})
    real = bug_loop._gh_json  # pyright: ignore[reportPrivateUsage]

    def with_view(*args: str) -> Any:
        return {"state": "OPEN"} if args[:2] == ("issue", "view") else real(*args)

    monkeypatch.setattr(bug_loop, "_gh_json", with_view)
    assert select_next("o/r", set()) == 2


def test_blocker_outage_is_not_an_empty_backlog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    boom = subprocess.CalledProcessError(1, ["gh"], stderr="rate limited")
    patch_gh(monkeypatch, [issue(1), issue(2)], {1: boom, 2: boom})
    with pytest.raises(BlockerLookupError):
        select_next("o/r", set())


def test_truncation_warning(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(bug_loop, "ISSUE_LIMIT", 2)
    patch_gh(monkeypatch, [issue(1), issue(2)], {})
    select_next("o/r", set())
    assert "truncated" in capsys.readouterr().err


def priority_warnings(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    labels: list[str],
) -> str:
    patch_gh(monkeypatch, [issue(1)], {}, labels=labels)
    select_ready("o/r", set(), 5, [])
    return capsys.readouterr().err


def test_misnamed_priority_labels_warn_once(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    err = priority_warnings(
        monkeypatch, capsys, ["high-priority", "low-priority", "bug"]
    )
    assert err.count("warning:") == 1
    assert "high-priority" in err and "low-priority" in err
    assert '--name "priority: high"' in err


def test_misnamed_priority_hint_uses_detected_label(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    err = priority_warnings(monkeypatch, capsys, ["low-priority"])
    assert 'gh label edit "low-priority" --name "priority: low"' in err
    assert "high-priority" not in err


def test_no_priority_warning_when_canonical_labels_exist(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        priority_warnings(monkeypatch, capsys, ["priority: high", "high-priority"])
        == ""
    )


def test_no_priority_warning_without_priority_labels(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    labels = ["bug", "top-priority", "high-priority-bug"]
    assert priority_warnings(monkeypatch, capsys, labels) == ""


# --- loop stop conditions --------------------------------------------------


def drive(
    queue: list[int], results: dict[int, RunResult]
) -> tuple[str, list[int], list[set[int]], list[str]]:
    ran: list[int] = []
    seen: list[set[int]] = []
    lines: list[str] = []
    pending = list(queue)

    def select(skipped: set[int]) -> int | None:
        seen.append(set(skipped))
        return pending.pop(0) if pending else None

    def run(n: int) -> RunResult:
        ran.append(n)
        return results[n]

    return loop(select, run, lines.append), ran, seen, lines


PR = "https://github.com/o/r/pull/1"
GOOD = RunResult(True, PR, verdict="ok", remaining={"five_hour": 80.0})
BAD = RunResult(False, None, verdict="ok")


def test_no_candidates() -> None:
    reason, ran, _, _ = drive([], {})
    assert (reason, ran) == ("no-candidates", [])


def test_low_budget_stops_after_iteration() -> None:
    low = RunResult(True, PR, verdict="low", remaining={"five_hour": 20.0})
    reason, ran, _, _ = drive([1, 2], {1: low, 2: GOOD})
    assert (reason, ran) == ("low-budget", [1])


def test_ok_verdict_continues() -> None:
    reason, ran, _, lines = drive([1, 2], {1: GOOD, 2: GOOD})
    assert (reason, ran) == ("no-candidates", [1, 2])
    assert "usage unknown" not in lines


def test_unknown_verdict_logs_and_continues() -> None:
    unknown = RunResult(True, PR)
    reason, ran, _, lines = drive([1, 2], {1: unknown, 2: unknown})
    assert (reason, ran) == ("no-candidates", [1, 2])
    assert lines.count("usage unknown") == 2


def test_failed_ticket_is_skipped_and_loop_moves_on() -> None:
    failed = RunResult(False, None, halt_reason="timeout", verdict="ok")
    reason, ran, seen, lines = drive([1, 2, 3], {1: failed, 2: BAD, 3: GOOD})
    assert (reason, ran) == ("no-candidates", [1, 2, 3])
    assert seen[1] == {1}
    assert lines[0].startswith("#1 FAILED (timeout)")
    assert lines[1].startswith("#2 FAILED (no reason)")


def test_usage_exhausted_stops_without_failed_line() -> None:
    cut_off = RunResult(False, None, halt_reason="usage-exhausted")
    reason, ran, _, lines = drive([1, 2], {1: cut_off, 2: GOOD})
    assert (reason, ran) == ("usage-exhausted", [1])
    assert not any("FAILED" in line for line in lines)


def test_permission_denied_stops_the_loop() -> None:
    denied = RunResult(False, None, halt_reason="permission-denied:implement")
    reason, ran, _, lines = drive([1, 2], {1: denied, 2: GOOD})
    assert (reason, ran) == ("permission-denied", [1])
    assert lines == ["#1 FAILED (permission-denied:implement)"]


def test_blocked_after_denial_stops_the_loop() -> None:
    blocked = RunResult(False, None, halt_reason="blocked:implement", denied=True)
    reason, ran, _, lines = drive([1, 2], {1: blocked, 2: GOOD})
    assert (reason, ran) == ("permission-denied", [1])
    assert lines == ["#1 FAILED (blocked:implement)"]


def test_iteration_log_line() -> None:
    both = RunResult(
        True, PR, verdict="ok", remaining={"five_hour": 72.0, "seven_day": 93.0}
    )
    _, _, _, lines = drive([1], {1: both})
    assert lines[0] == f"#1 ok pr={PR} remaining=five_hour 72%, seven_day 93%"


def test_iteration_log_line_without_usage() -> None:
    _, _, _, lines = drive([1], {1: RunResult(True, PR)})
    assert lines[0] == f"#1 ok pr={PR} remaining=unknown"


# --- runner JSON -----------------------------------------------------------


def patch_runner_run(
    monkeypatch: pytest.MonkeyPatch, stdout: str, returncode: int = 0
) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_run(args: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess(args, returncode, stdout, "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    return calls


def test_runner_json_parses_last_stdout_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = patch_runner_run(monkeypatch, 'progress\n{"a": 1}\n{"ok": true}\n\n', 1)
    assert bug_loop._runner_json("status", "--run-id", "x") == {  # pyright: ignore[reportPrivateUsage]
        "ok": True
    }
    assert calls == [[sys.executable, str(RUNNER), "status", "--run-id", "x"]]


@pytest.mark.parametrize("stdout", ["", "\n\n", "not json", "[1]", '"x"', "7"])
def test_runner_json_rejects_non_object_output(
    monkeypatch: pytest.MonkeyPatch, stdout: str
) -> None:
    patch_runner_run(monkeypatch, stdout)
    with pytest.raises(RunnerError):
        bug_loop._runner_json("status")  # pyright: ignore[reportPrivateUsage]


def patch_runner_json(
    monkeypatch: pytest.MonkeyPatch, outcome: Any
) -> list[tuple[str, ...]]:
    calls: list[tuple[str, ...]] = []

    def fake(*args: str) -> dict[str, Any]:
        calls.append(args)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(bug_loop, "_runner_json", fake)
    return calls


def test_preflight_returns_result_and_uses_run_dir_under_context_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reply = {"ok": True, "usage_verdict": "ok", "max_run_minutes": 360}
    calls = patch_runner_json(monkeypatch, reply)
    assert preflight(25.0, 7.5) == reply
    args = calls[0]
    assert args[0] == "preflight"
    run_dir = Path(args[args.index("--run-dir") + 1])
    assert run_dir.parent == Path(".context") / "runs"
    assert run_dir.name == f"bug-loop-preflight-{os.getpid()}"
    assert args[args.index("--session-limit") + 1] == "25"
    assert args[args.index("--weekly-limit") + 1] == "7.5"


@pytest.mark.parametrize(
    "reply,message",
    [
        ({"ok": False, "message": "add allow rules"}, "add allow rules"),
        ({"ok": False, "error": "boom"}, "boom"),
        ({"ok": False}, "preflight failed"),
        ({"ok": "yes", "max_run_minutes": 5}, "preflight failed"),
        ({"max_run_minutes": 5}, "preflight failed"),
    ],
)
def test_preflight_halt_raises_with_runner_message(
    monkeypatch: pytest.MonkeyPatch, reply: dict[str, Any], message: str
) -> None:
    patch_runner_json(monkeypatch, reply)
    with pytest.raises(RunnerError, match=message):
        preflight(25.0, 5.0)


@pytest.mark.parametrize("minutes", [None, 0, -3, True, "60", 1.5])
def test_preflight_rejects_bad_max_run_minutes(
    monkeypatch: pytest.MonkeyPatch, minutes: Any
) -> None:
    patch_runner_json(monkeypatch, {"ok": True, "max_run_minutes": minutes})
    with pytest.raises(RunnerError, match="max_run_minutes"):
        preflight(25.0, 5.0)


def test_preflight_missing_max_run_minutes_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_runner_json(monkeypatch, {"ok": True})
    with pytest.raises(RunnerError, match="max_run_minutes"):
        preflight(25.0, 5.0)


# --- run_ticket ------------------------------------------------------------

RUN_NAME = "20260101T000000Z-ticket-7-4242"
CONVERGED = {
    "phase_state": {"phase6": "success"},
    "loop_review": {"outcome": "converged"},
}
STATUS_OK = {
    "usage_verdict": "ok",
    "remaining": {"five_hour": 80.0},
    "halt_reason": None,
}


def patch_git(
    monkeypatch: pytest.MonkeyPatch,
    *,
    porcelain: str = "",
    checkout_rc: int = 0,
    pr_view: str = "",
) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_run(args: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        if args[:2] == ["git", "status"]:
            return subprocess.CompletedProcess(args, 0, porcelain, "")
        if args[:2] == ["git", "checkout"]:
            return subprocess.CompletedProcess(args, checkout_rc, "", "branch exists")
        if args[:3] == ["gh", "pr", "view"]:
            return subprocess.CompletedProcess(args, 0 if pr_view else 1, pr_view, "")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    return calls


class Launched:
    def __init__(self) -> None:
        self.argv: list[str] = []
        self.kwargs: dict[str, Any] = {}
        self.waits: list[float | None] = []
        self.kills: list[tuple[int, int]] = []


def patch_popen(
    monkeypatch: pytest.MonkeyPatch,
    *,
    stdout: str = "",
    wait: Callable[[int, float | None], int] | None = None,
) -> Launched:
    launched = Launched()

    class FakePopen:
        pid = 4242

        def __init__(self, argv: list[str], **kwargs: Any) -> None:
            launched.argv, launched.kwargs = argv, kwargs
            kwargs["stdout"].write(stdout)
            kwargs["stdout"].flush()

        def wait(self, timeout: float | None = None) -> int:
            launched.waits.append(timeout)
            return wait(len(launched.waits), timeout) if wait else 0

    monkeypatch.setattr(subprocess, "Popen", FakePopen)

    def killpg(pgid: int, sig: int) -> None:
        launched.kills.append((pgid, sig))

    monkeypatch.setattr(os, "killpg", killpg)
    return launched


def make_run(record: dict[str, Any] | str, name: str = RUN_NAME) -> Path:
    run_dir = Path(".context") / "runs" / name
    run_dir.mkdir(parents=True)
    text = record if isinstance(record, str) else json.dumps(record)
    (run_dir / "run.json").write_text(text)
    return run_dir


@pytest.fixture(autouse=True)
def in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


def test_run_ticket_success(monkeypatch: pytest.MonkeyPatch) -> None:
    git = patch_git(monkeypatch, pr_view="https://github.com/o/r/pull/3\n")
    launched = patch_popen(monkeypatch)
    status = patch_runner_json(monkeypatch, STATUS_OK)
    make_run(CONVERGED)
    result = run_ticket(7, 45, 25.0, 5.0)
    assert result == RunResult(
        True,
        "https://github.com/o/r/pull/3",
        halt_reason=None,
        verdict="ok",
        remaining={"five_hour": 80.0},
    )
    assert launched.argv == [
        sys.executable,
        str(RUNNER),
        "run",
        "--new",
        "--ticket",
        "7",
        "--base",
        "origin/main",
        "--session-limit",
        "25",
        "--weekly-limit",
        "5",
    ]
    assert launched.kwargs["start_new_session"] is True
    assert launched.kwargs["stdin"] == subprocess.DEVNULL
    assert launched.waits == [45 * 60]
    assert status == [
        (
            "status",
            "--run-id",
            RUN_NAME,
            "--session-limit",
            "25",
            "--weekly-limit",
            "5",
        )
    ]
    assert ["git", "fetch", "origin"] in git
    assert ["git", "checkout", "-b", "bug-loop/7", "--no-track", "origin/main"] in git
    assert ["gh", "pr", "view", "bug-loop/7", "--json", "url", "-q", ".url"] in git


def test_run_ticket_picks_newest_run_dir_of_this_pid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_git(monkeypatch)
    patch_popen(monkeypatch)
    status = patch_runner_json(monkeypatch, STATUS_OK)
    make_run({}, "20250101T000000Z-ticket-7-4242")
    make_run(CONVERGED)
    make_run({}, "20270101T000000Z-ticket-7-9999")
    make_run({}, "20270101T000000Z-ticket-17-4242")
    assert run_ticket(7, 45, 25.0, 5.0).ok is True
    assert status[0][2] == RUN_NAME


def test_run_ticket_not_converged_is_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_git(monkeypatch)
    patch_popen(monkeypatch)
    patch_runner_json(monkeypatch, STATUS_OK)
    make_run({**CONVERGED, "loop_review": {"outcome": "cap-reached"}})
    assert run_ticket(7, 45, 25.0, 5.0).ok is False


@pytest.mark.parametrize(
    "record",
    [
        {"phase_state": {"phase6": "failure"}, "loop_review": {"outcome": "converged"}},
        {"phase_state": {"phase6": "success"}},
        {"phase_state": "x", "loop_review": []},
        [],
        "not json",
    ],
)
def test_run_ticket_unreadable_or_incomplete_run_json_is_failure(
    monkeypatch: pytest.MonkeyPatch, record: Any
) -> None:
    patch_git(monkeypatch)
    patch_popen(monkeypatch)
    patch_runner_json(monkeypatch, STATUS_OK)
    make_run(record if isinstance(record, str) else json.dumps(record))
    assert run_ticket(7, 45, 25.0, 5.0).ok is False


def test_run_ticket_surfaces_status_halt_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_git(monkeypatch)
    patch_popen(monkeypatch)
    patch_runner_json(
        monkeypatch,
        {**STATUS_OK, "halt_reason": "usage-exhausted", "usage_verdict": "low"},
    )
    make_run({"phase_state": {"phase6": "started"}})
    result = run_ticket(7, 45, 25.0, 5.0)
    assert (result.ok, result.halt_reason, result.verdict) == (
        False,
        "usage-exhausted",
        "low",
    )


@pytest.mark.parametrize("extra,denied", [("", False), (', "denied": true', True)])
def test_run_ticket_reads_denied_from_output_file(
    monkeypatch: pytest.MonkeyPatch, extra: str, denied: bool
) -> None:
    patch_git(monkeypatch)
    line = f'{{"status": "halted", "halt_reason": "blocked:implement"{extra}}}\n'
    patch_popen(monkeypatch, stdout=line)
    patch_runner_json(monkeypatch, {**STATUS_OK, "halt_reason": "blocked:implement"})
    make_run({})
    assert run_ticket(7, 45, 25.0, 5.0).denied is denied


def test_run_ticket_no_run_dir_is_failed_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_git(monkeypatch)
    patch_popen(
        monkeypatch,
        stdout=(
            '{"run_id": "x"}\n'
            '{"status": "halted", "halt_reason": "invalid-inputs:pr_base"}\n'
        ),
    )
    status = patch_runner_json(monkeypatch, STATUS_OK)
    assert run_ticket(7, 45, 25.0, 5.0) == RunResult(
        False, None, halt_reason="invalid-inputs:pr_base"
    )
    assert status == []


@pytest.mark.parametrize(
    "stdout,reason",
    [
        ('{"status": "failed", "error": "ValueError: boom"}\n', "ValueError: boom"),
        ("Traceback\n", None),
        ("", None),
        ('{"status": "failed"}\n', None),
    ],
)
def test_run_ticket_no_run_dir_reason_from_output_file(
    monkeypatch: pytest.MonkeyPatch, stdout: str, reason: str | None
) -> None:
    patch_git(monkeypatch)
    patch_popen(monkeypatch, stdout=stdout)
    patch_runner_json(monkeypatch, STATUS_OK)
    assert run_ticket(7, 45, 25.0, 5.0).halt_reason == reason


def test_run_ticket_status_failure_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_git(monkeypatch)
    patch_popen(monkeypatch)
    patch_runner_json(monkeypatch, RunnerError("no json"))
    make_run(CONVERGED)
    result = run_ticket(7, 45, 25.0, 5.0)
    assert (result.ok, result.verdict, result.remaining, result.halt_reason) == (
        True,
        "unknown",
        {},
        None,
    )


def test_run_ticket_ignores_malformed_status_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_git(monkeypatch)
    patch_popen(monkeypatch)
    patch_runner_json(
        monkeypatch,
        {
            "usage_verdict": "bogus",
            "remaining": {"five_hour": "x", "seven_day": 9.0, "b": True},
            "halt_reason": 5,
        },
    )
    make_run(CONVERGED)
    result = run_ticket(7, 45, 25.0, 5.0)
    assert (result.verdict, result.remaining, result.halt_reason) == (
        "unknown",
        {"seven_day": 9.0},
        None,
    )


def test_run_ticket_interrupt_kills_group(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_git(monkeypatch)

    def wait(call: int, timeout: float | None) -> int:
        if call == 1:
            raise KeyboardInterrupt
        return 0

    launched = patch_popen(monkeypatch, wait=wait)
    with pytest.raises(KeyboardInterrupt):
        run_ticket(7, 45, 25.0, 5.0)
    assert launched.kills == [(4242, signal.SIGTERM)]


def test_run_ticket_timeout_kills_group_then_sigkill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_git(monkeypatch)

    def wait(_call: int, timeout: float | None) -> int:
        if timeout is not None:
            raise subprocess.TimeoutExpired(["runner"], timeout)
        return 0

    launched = patch_popen(monkeypatch, wait=wait)
    status = patch_runner_json(monkeypatch, STATUS_OK)
    make_run(CONVERGED)
    result = run_ticket(7, 1, 25.0, 5.0)
    assert launched.kills == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]
    assert (result.ok, result.halt_reason) == (False, "timeout")
    assert launched.waits[0] == 60
    assert status


def test_run_ticket_timeout_without_run_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_git(monkeypatch)

    def wait(_call: int, timeout: float | None) -> int:
        if timeout is not None:
            raise subprocess.TimeoutExpired(["runner"], timeout)
        return 0

    patch_popen(monkeypatch, stdout='{"status": "failed", "error": "x"}\n', wait=wait)
    assert run_ticket(7, 1, 25.0, 5.0).halt_reason == "timeout"


def test_run_ticket_timeout_no_sigkill_when_runner_exits_on_sigterm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_git(monkeypatch)

    def wait(call: int, timeout: float | None) -> int:
        if call == 1:
            raise subprocess.TimeoutExpired(["runner"], timeout or 0)
        return 0

    launched = patch_popen(monkeypatch, wait=wait)
    patch_runner_json(monkeypatch, STATUS_OK)
    make_run(CONVERGED)
    result = run_ticket(7, 1, 25.0, 5.0)
    assert launched.kills == [(4242, signal.SIGTERM)]
    assert (result.ok, result.halt_reason) == (False, "timeout")


def test_run_ticket_stop_ignores_already_gone_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_git(monkeypatch)

    def wait(call: int, timeout: float | None) -> int:
        if call == 1:
            raise subprocess.TimeoutExpired(["runner"], timeout or 0)
        return 0

    patch_popen(monkeypatch, wait=wait)

    def gone(_pgid: int, _sig: int) -> None:
        raise ProcessLookupError

    monkeypatch.setattr(os, "killpg", gone)
    assert run_ticket(7, 1, 25.0, 5.0).halt_reason == "timeout"


def test_run_ticket_dirty_tree_never_branches_or_runs_runner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = patch_git(monkeypatch, porcelain=" M file.py\n")

    def no_popen(*_a: Any, **_k: Any) -> None:
        raise AssertionError("runner started")

    monkeypatch.setattr(subprocess, "Popen", no_popen)
    with pytest.raises(DirtyTreeError):
        run_ticket(7, 45, 25.0, 5.0)
    assert not any(c[:2] == ["git", "checkout"] for c in calls)


def test_run_ticket_checkout_failure_fails_only_that_ticket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_git(monkeypatch, checkout_rc=128)

    def no_popen(*_a: Any, **_k: Any) -> None:
        raise AssertionError("runner started")

    monkeypatch.setattr(subprocess, "Popen", no_popen)
    assert run_ticket(7, 45, 25.0, 5.0) == RunResult(False, None)


# --- CLI -------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,value", [("25", 25.0), ("0", 0.0), ("100", 100.0), ("7.5", 7.5)]
)
def test_session_limit_accepts(text: str, value: float) -> None:
    assert bug_loop._session_limit(text) == value  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize("text", ["-1", "101", "abc", "nan", "inf", ""])
def test_session_limit_rejects(text: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        bug_loop._session_limit(text)  # pyright: ignore[reportPrivateUsage]


PREFLIGHT_OK = {"ok": True, "usage_verdict": "ok", "max_run_minutes": 360}


class Harness:
    def __init__(self) -> None:
        self.preflights: list[tuple[float, float]] = []
        self.runs: list[Callable[[int], RunResult]] = []


def patch_main(
    monkeypatch: pytest.MonkeyPatch,
    outcome: Any = "no-candidates",
    *,
    dirty: bool = False,
    pre: Any = PREFLIGHT_OK,
) -> Harness:
    seen = Harness()

    def fake_preflight(session_limit: float, weekly_limit: float) -> dict[str, Any]:
        seen.preflights.append((session_limit, weekly_limit))
        if isinstance(pre, BaseException):
            raise pre
        return dict(pre)

    def fake_loop(
        _select: Callable[[set[int]], int | None],
        run: Callable[[int], RunResult],
        *_a: Any,
    ) -> str:
        seen.runs.append(run)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(bug_loop, "_tree_dirty", lambda: dirty)
    monkeypatch.setattr(bug_loop, "_out", fake_out("o/r\n"))
    monkeypatch.setattr(bug_loop, "preflight", fake_preflight)
    monkeypatch.setattr(bug_loop, "loop", fake_loop)
    return seen


@pytest.mark.parametrize(
    "outcome,code",
    [
        ("no-candidates", 0),
        ("low-budget", 0),
        ("usage-exhausted", 0),
        ("permission-denied", 1),
        (RunnerError("x"), 1),
        (BlockerLookupError("x"), 1),
        (DirtyTreeError("x"), 1),
        (json.JSONDecodeError("bad", "", 0), 1),
        (FileNotFoundError("gh"), 1),
        (subprocess.CalledProcessError(1, ["git", "fetch"], stderr="nope"), 1),
        (KeyboardInterrupt(), 130),
    ],
)
def test_main_exit_codes(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    outcome: Any,
    code: int,
) -> None:
    patch_main(monkeypatch, outcome)
    assert main([]) == code
    out = capsys.readouterr().out
    if isinstance(outcome, str):
        assert out.strip().endswith(f"stopped: {outcome}")


def test_main_preflight_halt_exits_1_with_message_and_never_loops(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen = patch_main(monkeypatch, pre=RunnerError("add allow rules"))
    assert main([]) == 1
    assert "add allow rules" in capsys.readouterr().err
    assert seen.runs == []


def test_main_missing_runner_exits_1_naming_path_before_preflight(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing = tmp_path / "nope" / "pickup_runner.py"
    monkeypatch.setattr(bug_loop, "RUNNER", missing)
    seen = patch_main(monkeypatch)
    assert main([]) == 1
    assert str(missing) in capsys.readouterr().err
    assert seen.preflights == []


def test_main_low_preflight_verdict_returns_low_budget_without_looping(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen = patch_main(monkeypatch, pre={**PREFLIGHT_OK, "usage_verdict": "low"})
    assert main([]) == 0
    assert capsys.readouterr().out.strip().endswith("stopped: low-budget")
    assert seen.runs == []


def test_main_exhausted_preflight_returns_usage_exhausted_without_looping(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen = patch_main(monkeypatch, pre={**PREFLIGHT_OK, "usage_exhausted": True})
    assert main([]) == 0
    assert capsys.readouterr().out.strip().endswith("stopped: usage-exhausted")
    assert seen.runs == []


def test_main_preflight_probe_429_stops_usage_exhausted_without_looping(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def no_loop(*_a: Any) -> str:
        raise AssertionError("loop ran")

    monkeypatch.setattr(bug_loop, "_tree_dirty", lambda: False)
    monkeypatch.setattr(bug_loop, "_out", fake_out("o/r\n"))
    monkeypatch.setattr(
        bug_loop,
        "_runner_json",
        lambda *_a: {"ok": False, "usage_exhausted": True, "message": "429"},
    )
    monkeypatch.setattr(bug_loop, "loop", no_loop)
    assert main([]) == 0
    assert capsys.readouterr().out.strip().endswith("stopped: usage-exhausted")


@pytest.mark.parametrize("verdict", ["unknown", None])
def test_main_unknown_preflight_verdict_logs_and_loops(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    verdict: str | None,
) -> None:
    pre = {k: v for k, v in PREFLIGHT_OK.items() if k != "usage_verdict"}
    if verdict:
        pre["usage_verdict"] = verdict
    seen = patch_main(monkeypatch, pre=pre)
    assert main([]) == 0
    assert "usage unknown" in capsys.readouterr().out
    assert len(seen.runs) == 1


def patch_run_ticket(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    calls: list[tuple[Any, ...]] = []

    def fake(*args: Any) -> RunResult:
        calls.append(args)
        return GOOD

    monkeypatch.setattr(bug_loop, "run_ticket", fake)
    return calls


def test_main_ticket_timeout_defaults_to_preflight_max_run_minutes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = patch_main(monkeypatch, pre={**PREFLIGHT_OK, "max_run_minutes": 240})
    calls = patch_run_ticket(monkeypatch)
    main([])
    seen.runs[0](5)
    assert calls == [(5, 240, 25.0, 5.0)]


def test_main_explicit_ticket_timeout_overrides_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = patch_main(monkeypatch)
    calls = patch_run_ticket(monkeypatch)
    main(["--ticket-timeout", "7"])
    seen.runs[0](5)
    assert calls[0][1] == 7


def test_main_limits_reach_preflight_and_run_ticket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = patch_main(monkeypatch)
    calls = patch_run_ticket(monkeypatch)
    main([])
    main(["--session-limit", "40", "--weekly-limit", "30"])
    seen.runs[0](1)
    seen.runs[1](1)
    assert seen.preflights == [(25.0, 5.0), (40.0, 30.0)]
    assert [c[2:] for c in calls] == [(25.0, 5.0), (40.0, 30.0)]


def test_main_rejects_bad_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_main(monkeypatch)
    for flag in ("--session-limit", "--weekly-limit"):
        with pytest.raises(SystemExit) as exc:
            main([flag, "101"])
        assert exc.value.code == 2


def test_main_refuses_dirty_tree_before_preflight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = patch_main(monkeypatch, dirty=True)
    assert main([]) == 1
    assert seen.preflights == []
    assert seen.runs == []
