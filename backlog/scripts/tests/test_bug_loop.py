"""bug-loop selection, usage reading, and stop conditions (#510)."""

from __future__ import annotations

import argparse
import json
import subprocess  # nosec B404
from collections.abc import Callable
from typing import Any

import bug_loop
import pytest
from bug_loop import (
    BlockerLookupError,
    DirtyTreeError,
    RunResult,
    body_blockers,
    in_flight_numbers,
    loop,
    main,
    parse_result,
    rank_candidates,
    read_remaining_pct,
    run_ticket,
    select_next,
    select_ready,
)

# A rate_limit_event captured from `claude -p --output-format stream-json --verbose`.
RATE = (
    '{"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", '
    '"rateLimitType": "five_hour", "unifiedWindows": {"five_hour": '
    '{"utilization": %s, "resetsAt": 1793056800}, "seven_day": '
    '{"utilization": 0.07, "resetsAt": 1793451600}}}}'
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


# --- usage and result parsing ----------------------------------------------


def test_read_remaining_pct_from_live_event() -> None:
    assert read_remaining_pct(RATE % "0.28") == 72.0


def test_last_event_wins() -> None:
    assert (
        read_remaining_pct("\n".join([RATE % "0.1", "not json", RATE % "0.5"])) == 50.0
    )


@pytest.mark.parametrize("util", ['"0.3"', "true", "1.5", "-0.1", "null"])
def test_unusable_utilization_is_unknown(util: str) -> None:
    assert read_remaining_pct(RATE % util) is None


def test_no_event_or_bad_last_event_is_unknown() -> None:
    assert read_remaining_pct("") is None
    assert read_remaining_pct('{"type": "result"}') is None
    assert read_remaining_pct(RATE % "0.2" + "\n" + RATE % "9") is None
    assert read_remaining_pct('{"type": "rate_limit_event"}') is None


def test_parse_result() -> None:
    def result(**kw: Any) -> str:
        return json.dumps({"type": "result", **kw})

    text = "PRs https://github.com/o/r/pull/1 then https://github.com/o/r/pull/22"
    assert parse_result(result(is_error=False, result=text)) == (
        True,
        "https://github.com/o/r/pull/22",
    )
    assert parse_result(result(is_error=True, result="x")) == (False, None)
    assert parse_result(RATE % "0.1") == (False, None)


# --- selection -------------------------------------------------------------


def patch_gh(
    monkeypatch: pytest.MonkeyPatch,
    issues: list[dict[str, Any]],
    blocked: dict[int, Any],
    labels: list[str] | None = None,
) -> None:
    """Canned gh/git output; `blocked[n]` is a list of blockers, or an exception."""

    def gh_json(*args: str) -> Any:
        if args[:2] == ("issue", "list"):
            return issues
        if args[:2] == ("label", "list"):
            return [{"name": n} for n in labels or []]
        if args[:2] == ("pr", "list"):
            return []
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
    queue: list[int],
    results: dict[int, RunResult],
    usage: list[float | None],
    limit: float = 25,
) -> tuple[str, list[int], list[set[int]], list[str]]:
    """Run loop() with a fake selector, claude runner and usage reader."""
    ran: list[int] = []
    seen: list[set[int]] = []
    lines: list[str] = []
    pending = list(queue)
    readings = iter(usage)

    def select(skipped: set[int]) -> int | None:
        seen.append(set(skipped))
        return pending.pop(0) if pending else None

    def run(n: int) -> RunResult:
        ran.append(n)
        return results[n]

    reason = loop(select, run, lambda _s: next(readings), limit, lines.append)
    return reason, ran, seen, lines


GOOD = RunResult(True, "https://github.com/o/r/pull/1", "")
BAD = RunResult(False, None, "")


def test_no_candidates() -> None:
    reason, ran, _, _ = drive([], {}, [])
    assert (reason, ran) == ("no-candidates", [])


def test_low_budget_stops_after_iteration() -> None:
    reason, ran, _, _ = drive([1, 2], {1: GOOD, 2: GOOD}, [20.0, 90.0])
    assert (reason, ran) == ("low-budget", [1])


def test_budget_equal_to_limit_stops_and_above_continues() -> None:
    assert drive([1, 2], {1: GOOD, 2: GOOD}, [25.0, 90.0])[0] == "low-budget"
    reason, ran, _, _ = drive([1, 2], {1: GOOD, 2: GOOD}, [26.0, 90.0])
    assert (reason, ran) == ("no-candidates", [1, 2])


def test_failed_ticket_is_skipped_and_loop_moves_on() -> None:
    reason, ran, seen, _ = drive([1, 2], {1: BAD, 2: GOOD}, [80.0, 70.0])
    assert ran == [1, 2]
    assert seen[1] == {1}
    assert reason == "no-candidates"


def test_unknown_usage_fails_closed() -> None:
    reason, ran, _, lines = drive([1, 2], {1: GOOD, 2: GOOD}, [None, 90.0])
    assert (reason, ran) == ("usage-unknown", [1])
    assert lines[-1].startswith("usage unknown")


def test_failed_run_with_no_usage_event_stops_as_unknown() -> None:
    assert drive([1, 2], {1: BAD, 2: GOOD}, [None, 90.0])[0] == "usage-unknown"


def test_iteration_log_line() -> None:
    _, _, _, lines = drive([1, 2], {1: GOOD, 2: BAD}, [72.0, 61.5])
    assert lines[0] == "#1 ok pr=https://github.com/o/r/pull/1 remaining=72%"
    assert lines[1] == "#2 FAILED pr=n/a remaining=61.5%"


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


def patch_main(
    monkeypatch: pytest.MonkeyPatch, outcome: Any, dirty: bool = False
) -> list[float]:
    limits: list[float] = []

    def fake_loop(*args: Any) -> str:
        limits.append(args[3])
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(bug_loop, "_tree_dirty", lambda: dirty)
    monkeypatch.setattr(bug_loop, "_out", fake_out("o/r\n"))
    monkeypatch.setattr(bug_loop, "loop", fake_loop)
    return limits


@pytest.mark.parametrize(
    "outcome,code",
    [
        ("no-candidates", 0),
        ("low-budget", 0),
        ("usage-unknown", 2),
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


def test_main_default_and_override_session_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limits = patch_main(monkeypatch, "low-budget")
    main([])
    main(["--session-limit", "40"])
    assert limits == [25.0, 40.0]


def test_main_rejects_bad_session_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_main(monkeypatch, "low-budget")
    with pytest.raises(SystemExit) as exc:
        main(["--session-limit", "101"])
    assert exc.value.code == 2


def test_main_refuses_dirty_tree_without_looping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limits = patch_main(monkeypatch, "low-budget", dirty=True)
    assert main([]) == 1
    assert limits == []


# --- run_ticket ------------------------------------------------------------


def patch_subprocess(
    monkeypatch: pytest.MonkeyPatch,
    *,
    porcelain: str = "",
    checkout_rc: int = 0,
    claude: Any = None,
    pr_view: str = "",
) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_run(args: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        if args[:2] == ["git", "status"]:
            return subprocess.CompletedProcess(args, 0, porcelain, "")
        if args[:2] == ["git", "checkout"]:
            return subprocess.CompletedProcess(args, checkout_rc, "", "branch exists")
        if args[:3] == ["gh", "pr", "view"]:
            return subprocess.CompletedProcess(args, 0 if pr_view else 1, pr_view, "")
        if args[0] == "claude":
            if isinstance(claude, BaseException):
                raise claude
            return claude
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    return calls


def test_run_ticket_success(monkeypatch: pytest.MonkeyPatch) -> None:
    out = json.dumps(
        {"type": "result", "is_error": False, "result": "https://github.com/o/r/pull/3"}
    )
    calls = patch_subprocess(
        monkeypatch, claude=subprocess.CompletedProcess([], 0, out, "")
    )
    result = run_ticket(7, 45)
    assert (result.ok, result.pr_url) == (True, "https://github.com/o/r/pull/3")
    assert ["git", "checkout", "-b", "bug-loop/7", "--no-track", "origin/main"] in calls
    assert ["git", "fetch", "origin"] in calls
    claude = next(c for c in calls if c[0] == "claude")
    assert claude[2] == "/ticket-pickup --ticket 7 --base origin/main"


def test_run_ticket_pr_url_falls_back_to_branch_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = json.dumps({"type": "result", "is_error": False, "result": "done"})
    calls = patch_subprocess(
        monkeypatch,
        claude=subprocess.CompletedProcess([], 0, out, ""),
        pr_view="https://github.com/o/r/pull/9\n",
    )
    assert run_ticket(7, 45).pr_url == "https://github.com/o/r/pull/9"
    assert ["gh", "pr", "view", "bug-loop/7", "--json", "url", "-q", ".url"] in calls


def test_run_ticket_no_pr_anywhere_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    out = json.dumps({"type": "result", "is_error": False, "result": "done"})
    patch_subprocess(monkeypatch, claude=subprocess.CompletedProcess([], 0, out, ""))
    assert run_ticket(7, 45).pr_url is None


def test_run_ticket_nonzero_exit_is_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    out = json.dumps({"type": "result", "is_error": False, "result": ""})
    patch_subprocess(monkeypatch, claude=subprocess.CompletedProcess([], 1, out, ""))
    assert run_ticket(7, 45).ok is False


def test_run_ticket_dirty_tree_never_branches_or_runs_claude(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = patch_subprocess(monkeypatch, porcelain=" M file.py\n")
    with pytest.raises(DirtyTreeError):
        run_ticket(7, 45)
    assert not any(c[:2] == ["git", "checkout"] or c[0] == "claude" for c in calls)


def test_run_ticket_checkout_failure_fails_only_that_ticket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = patch_subprocess(monkeypatch, checkout_rc=128)
    assert run_ticket(7, 45) == RunResult(False, None, "")
    assert not any(c[0] == "claude" for c in calls)


def test_run_ticket_timeout_keeps_partial_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    timeout = subprocess.TimeoutExpired(["claude"], 1, output=b"partial")
    patch_subprocess(monkeypatch, claude=timeout)
    assert run_ticket(7, 1) == RunResult(False, None, "partial")
