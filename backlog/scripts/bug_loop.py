"""bug-loop (#510): pick the highest-impact ready `bug` ticket, run it through
`pickup_runner.py`, and repeat until the usage budget runs low. Usage and
permission-denial policy live in `pickup_runner.py`.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import signal
import subprocess  # nosec B404
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

_MISNAMED_PRIORITY_RE = re.compile(r"(critical|high|medium|low)-priority")
PRIORITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
UNLABELLED_RANK = 4
EXCLUDED_LABELS = frozenset({"epic", "initiative", "needs-grooming", "open-decision"})
ISSUE_LIMIT = 1000
DEFAULT_SESSION_LIMIT = 25.0
DEFAULT_WEEKLY_LIMIT = 5.0
STOP_GRACE_SEC = 30
RUNNER = (
    Path(__file__).resolve().parents[2]
    / "ticket-pickup"
    / "scripts"
    / "pickup_runner.py"
)

_BLOCKED_BY_RE = re.compile(r"(?im)^[^\w#\n]*blocked by[^\w#\n]*(.*)$")


class BlockerLookupError(RuntimeError):
    """Every candidate was skipped because its blocker lookup failed."""


class DirtyTreeError(RuntimeError):
    """Tracked files have uncommitted changes, so a new branch is not independent."""


class RunnerError(RuntimeError):
    """pickup_runner.py is missing, halted its preflight, or printed no JSON."""


@dataclass
class RunResult:
    ok: bool
    pr_url: str | None
    halt_reason: str | None = None
    verdict: str = "unknown"
    remaining: dict[str, float] = field(default_factory=dict[str, float])
    denied: bool = False


def _obj(value: Any) -> dict[str, Any]:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def _last_object(text: str) -> dict[str, Any] | None:
    lines = [line for line in text.splitlines() if line.strip()]
    try:
        value: Any = json.loads(lines[-1]) if lines else None
    except ValueError:
        return None
    return _obj(value) if isinstance(value, dict) else None


def _runner_json(*args: str) -> dict[str, Any]:
    proc = subprocess.run(  # nosec B603
        [sys.executable, str(RUNNER), *args], capture_output=True, text=True
    )
    result = _last_object(proc.stdout)
    if result is None:
        raise RunnerError(f"pickup_runner.py {args[0]}: no JSON on stdout")
    return result


def _limit_args(session_limit: float, weekly_limit: float) -> list[str]:
    return [
        "--session-limit",
        f"{session_limit:g}",
        "--weekly-limit",
        f"{weekly_limit:g}",
    ]


def preflight(session_limit: float, weekly_limit: float) -> dict[str, Any]:
    run_dir = Path(".context") / "runs" / f"bug-loop-preflight-{os.getpid()}"
    result = _runner_json(
        "preflight",
        "--run-dir",
        str(run_dir),
        *_limit_args(session_limit, weekly_limit),
    )
    if result.get("usage_exhausted") is True:
        return result
    if result.get("ok") is not True:
        raise RunnerError(
            str(result.get("message") or result.get("error") or "preflight failed")
        )
    minutes = result.get("max_run_minutes")
    if not isinstance(minutes, int) or isinstance(minutes, bool) or minutes < 1:
        raise RunnerError(
            f"preflight max_run_minutes is not a positive integer: {minutes!r}"
        )
    return result


def _priority(issue: dict[str, Any]) -> int:
    ranks = [
        PRIORITY_RANK.get(label["name"].removeprefix("priority: "), UNLABELLED_RANK)
        for label in issue["labels"]
        if label["name"].startswith("priority: ")
    ]
    return min(ranks, default=UNLABELLED_RANK)


def rank_candidates(
    issues: list[dict[str, Any]],
    *,
    require_independent: bool,
    in_flight: set[int],
    skipped: set[int],
) -> list[dict[str, Any]]:
    """Eligible issues, best first: priority, then oldest, then lowest number."""
    keep: list[dict[str, Any]] = []
    for issue in issues:
        names = {label["name"] for label in issue["labels"]}
        if names & EXCLUDED_LABELS or issue["number"] in in_flight | skipped:
            continue
        if require_independent and "independent" not in names:
            continue
        keep.append(issue)
    return sorted(keep, key=lambda i: (_priority(i), i["createdAt"], i["number"]))


def in_flight_numbers(
    numbers: set[int], prs: list[dict[str, Any]], heads: list[str]
) -> set[int]:
    """Issues an open PR closes, or named by an open PR head / remote branch."""
    refs = [pr["headRefName"] for pr in prs] + heads
    closed = {ref["number"] for pr in prs for ref in pr["closingIssuesReferences"]}
    return {
        n
        for n in numbers
        if n in closed or any(re.search(rf"(^|[/_-]){n}([/_-]|$)", r) for r in refs)
    }


def body_blockers(body: str) -> list[int]:
    """Issue numbers on a `Blocked by:` line in a ticket body."""
    return [
        int(n)
        for line in _BLOCKED_BY_RE.findall(body)
        for n in re.findall(r"#(\d+)", line)
    ]


def _out(*args: str) -> str:
    return subprocess.run(  # nosec B603
        args, check=True, capture_output=True, text=True
    ).stdout  # raises CalledProcessError


def _gh_json(*args: str) -> Any:
    return json.loads(_out("gh", *args))


def is_blocked(repo: str, issue: dict[str, Any]) -> bool:
    """Open native blocked-by dependency, or an open issue on a `Blocked by:`
    body line. Raises on any lookup failure (the caller fails closed).
    ponytail: native list is the first page (30); fine for blocker counts."""
    n = issue["number"]
    native = _gh_json("api", f"repos/{repo}/issues/{n}/dependencies/blocked_by")
    if any(b["state"] == "open" for b in native):
        return True
    return any(
        _gh_json("issue", "view", str(m), "--repo", repo, "--json", "state")["state"]
        == "OPEN"
        for m in body_blockers(issue.get("body") or "")
    )


def parent_in_flight(
    repo: str,
    issue: dict[str, Any],
    skipped: set[int],
    prs: list[dict[str, Any]],
    heads: list[str],
) -> bool:
    """True when the issue's native parent is skipped, or has an open PR or branch."""
    url = _gh_json("api", f"repos/{repo}/issues/{issue['number']}").get(
        "parent_issue_url"
    )
    if not url:
        return False
    parent = int(url.rsplit("/", 1)[1])
    return parent in skipped or bool(in_flight_numbers({parent}, prs, heads))


def select_ready(
    repo: str, skipped: set[int], count: int, filters: list[str]
) -> list[int]:
    """Up to `count` eligible, unblocked issue numbers, best first. `filters` are
    extra `gh issue list` arguments, e.g. ["--label", "bug"]."""
    issues = _gh_json(
        "issue",
        "list",
        "--repo",
        repo,
        "--state",
        "open",
        *filters,
        "--limit",
        str(ISSUE_LIMIT),
        "--json",
        "number,labels,createdAt,body",
    )
    if len(issues) >= ISSUE_LIMIT:
        print(f"warning: {ISSUE_LIMIT} open issues; list truncated", file=sys.stderr)
    labels = _gh_json(
        "label", "list", "--repo", repo, "--limit", "1000", "--json", "name"
    )
    names = [label["name"] for label in labels]
    if not any(n.startswith("priority: ") for n in names):
        misnamed = [m for n in names if (m := _MISNAMED_PRIORITY_RE.fullmatch(n))]
        if misnamed:
            first = misnamed[0]
            print(
                f"warning: priority labels {', '.join(m[0] for m in misnamed)} are "
                f'not ranked; rename them, e.g. gh label edit "{first[0]}" '
                f'--name "priority: {first[1]}"',
                file=sys.stderr,
            )
    prs = _gh_json(
        "pr",
        "list",
        "--repo",
        repo,
        "--state",
        "open",
        "--limit",
        "1000",
        "--json",
        "headRefName,closingIssuesReferences",
    )
    heads = [
        line.split("\t")[1].removeprefix("refs/heads/")
        for line in _out("git", "ls-remote", "--heads", "origin").splitlines()
    ]
    ranked = rank_candidates(
        issues,
        # ponytail: repos without the label degrade to no requirement
        require_independent=any(label["name"] == "independent" for label in labels),
        in_flight=in_flight_numbers({i["number"] for i in issues}, prs, heads),
        skipped=skipped,
    )
    ready: list[int] = []
    failed = 0
    for issue in ranked:
        if len(ready) == count:
            break
        try:
            if not is_blocked(repo, issue) and not parent_in_flight(
                repo, issue, skipped, prs, heads
            ):
                ready.append(issue["number"])
        except (subprocess.CalledProcessError, ValueError, KeyError) as exc:
            failed += 1
            print(
                f"warning: dependency lookup failed for #{issue['number']}: {exc}",
                file=sys.stderr,
            )
    if failed and not ready:
        raise BlockerLookupError(f"dependency lookup failed for {failed} candidate(s)")
    return ready


def select_next(repo: str, skipped: set[int]) -> int | None:
    return next(iter(select_ready(repo, skipped, 1, ["--label", "bug"])), None)


def _git(*args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # nosec B603 B607
        ["git", *args], check=check, capture_output=True, text=True
    )


def _tree_dirty() -> bool:
    # Untracked files (e.g. review logs) carry over harmlessly; tracked edits do not.
    return bool(
        _git("status", "--porcelain", "--untracked-files=no", check=True).stdout.strip()
    )


def _pr_url_for_branch(branch: str) -> str | None:
    view = subprocess.run(  # nosec B603 B607
        ["gh", "pr", "view", branch, "--json", "url", "-q", ".url"],
        capture_output=True,
        text=True,
    )
    return view.stdout.strip() or None if view.returncode == 0 else None


def _signal_group(pgid: int, sig: signal.Signals) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pgid, sig)


def _stop(proc: subprocess.Popen[Any]) -> None:
    # SIGTERM first: the runner's handler stops its own children.
    _signal_group(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=STOP_GRACE_SEC)
    except subprocess.TimeoutExpired:
        _signal_group(proc.pid, signal.SIGKILL)
        proc.wait()


def _output(path: Path) -> dict[str, Any]:
    try:
        return _last_object(path.read_text(errors="replace")) or {}
    except OSError:
        return {}


def _output_reason(path: Path) -> str | None:
    last = _output(path)
    reason = last.get("halt_reason") or last.get("error")
    return reason if isinstance(reason, str) else None


def _run_json_ok(run_dir: Path) -> bool:
    try:
        record = _obj(json.loads((run_dir / "run.json").read_text()))
    except (OSError, ValueError):
        return False
    return (
        _obj(record.get("phase_state")).get("phase6") == "success"
        and _obj(record.get("loop_review")).get("outcome") == "converged"
    )


def run_ticket(
    n: int, timeout_min: int, session_limit: float, weekly_limit: float
) -> RunResult:
    _git("fetch", "origin", check=True)
    if _tree_dirty():
        raise DirtyTreeError(f"tracked files changed before #{n}; refusing to branch")
    checkout = _git("checkout", "-b", f"bug-loop/{n}", "--no-track", "origin/main")
    if checkout.returncode:
        print(f"warning: #{n}: {checkout.stderr.strip()}", file=sys.stderr)
        return RunResult(False, None)
    out_path = Path(".context") / f"bug-loop-{n}.out"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    timed_out = False
    with out_path.open("w") as out:
        proc = subprocess.Popen(  # nosec B603
            [
                sys.executable,
                str(RUNNER),
                "run",
                "--new",
                "--ticket",
                str(n),
                "--base",
                "origin/main",
                *_limit_args(session_limit, weekly_limit),
            ],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        try:
            proc.wait(timeout=timeout_min * 60)
        except subprocess.TimeoutExpired:
            timed_out = True
            _stop(proc)
        except BaseException:
            _stop(proc)
            raise
    runs = sorted((Path(".context") / "runs").glob(f"*-ticket-{n}-{proc.pid}"))
    if not runs:
        return RunResult(
            False,
            None,
            halt_reason="timeout" if timed_out else _output_reason(out_path),
        )
    run_dir = runs[-1]
    pr_url = _pr_url_for_branch(f"bug-loop/{n}")
    try:
        status = _runner_json(
            "status",
            "--run-id",
            run_dir.name,
            *_limit_args(session_limit, weekly_limit),
        )
    except RunnerError:
        status = {}
    reason = status.get("halt_reason")
    verdict = status.get("usage_verdict")
    remaining = {
        name: float(pct)
        for name, pct in _obj(status.get("remaining")).items()
        if isinstance(pct, (int, float)) and not isinstance(pct, bool)
    }
    return RunResult(
        ok=not timed_out and _run_json_ok(run_dir),
        pr_url=pr_url,
        halt_reason="timeout"
        if timed_out
        else reason
        if isinstance(reason, str)
        else None,
        verdict=verdict if verdict in ("ok", "low", "unknown") else "unknown",
        remaining=remaining,
        denied=bool(_output(out_path).get("denied")),
    )


def loop(
    select: Callable[[set[int]], int | None],
    run: Callable[[int], RunResult],
    log: Callable[[str], None] = lambda line: print(line, flush=True),
) -> str:
    """Returns why it stopped: no-candidates, low-budget, usage-exhausted, or
    permission-denied."""
    skipped: set[int] = set()
    while (n := select(skipped)) is not None:
        result = run(n)
        skipped.add(n)  # nothing is ever retried, success or failure
        reason = result.halt_reason
        if reason == "usage-exhausted":
            return "usage-exhausted"
        if reason and (result.denied or reason.startswith("permission-denied")):
            log(f"#{n} FAILED ({reason})")
            return "permission-denied"
        shown = ", ".join(f"{name} {pct:g}%" for name, pct in result.remaining.items())
        status = "ok" if result.ok else f"FAILED ({reason or 'no reason'})"
        log(f"#{n} {status} pr={result.pr_url or 'n/a'} remaining={shown or 'unknown'}")
        if result.verdict == "low":
            return "low-budget"
        if result.verdict == "unknown":
            log("usage unknown")
    return "no-candidates"


def _session_limit(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = float("nan")
    if not 0 <= value <= 100:  # also rejects nan
        raise argparse.ArgumentTypeError(f"{text!r} is not a number from 0 to 100")
    return value


def _positive_int(text: str) -> int:
    if not text.isdecimal() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"{text!r} is not a positive integer")
    return int(text)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="bug_loop.py",
        description="Run /ticket-pickup on the highest-impact ready bug until the "
        "usage budget runs low.",
    )
    parser.add_argument(
        "--session-limit",
        type=_session_limit,
        default=DEFAULT_SESSION_LIMIT,
        metavar="PCT",
        help="stop at or below PCT of the five-hour allowance left (0-100, default 25)",
    )
    parser.add_argument(
        "--weekly-limit",
        type=_session_limit,
        default=DEFAULT_WEEKLY_LIMIT,
        metavar="PCT",
        help="stop at or below PCT of the seven-day allowance left (0-100, default 5)",
    )
    parser.add_argument(
        "--ticket-timeout",
        type=_positive_int,
        default=None,
        metavar="MIN",
        help="kill a ticket run after MIN minutes (default: the runner's "
        "max_run_minutes)",
    )
    args = parser.parse_args(argv)
    try:
        if _tree_dirty():
            raise DirtyTreeError("tracked files have uncommitted changes")
        repo = _out(
            "gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"
        ).strip()
        if not RUNNER.is_file():
            raise RunnerError(f"pickup_runner.py not found at {RUNNER}")
        pre = preflight(args.session_limit, args.weekly_limit)
        if pre.get("usage_exhausted") is True:
            reason = "usage-exhausted"
        elif pre.get("usage_verdict") == "low":
            reason = "low-budget"
        else:
            if pre.get("usage_verdict") != "ok":
                print("usage unknown", flush=True)
            timeout = args.ticket_timeout or pre["max_run_minutes"]
            reason = loop(
                lambda skipped: select_next(repo, skipped),
                lambda n: run_ticket(n, timeout, args.session_limit, args.weekly_limit),
            )
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except subprocess.CalledProcessError as exc:
        print(
            f"error: {' '.join(map(str, exc.cmd))}: {(exc.stderr or '').strip()}",
            file=sys.stderr,
        )
        return 1
    except (BlockerLookupError, DirtyTreeError, RunnerError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (json.JSONDecodeError, OSError) as exc:  # bad gh output, missing gh
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"stopped: {reason}")
    return 1 if reason == "permission-denied" else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
