"""bug-loop (#510): pick the highest-impact ready `bug` ticket, run /ticket-pickup
on it headlessly, and repeat until the five-hour session budget runs low.

Spike result — reading usage headlessly: `claude -p ... --output-format
stream-json --verbose` emits a `rate_limit_event` whose
`rate_limit_info.unifiedWindows.five_hour.utilization` is a 0-1 fraction
(observed `0.28` live on claude 2.1.302). Statusline `rate_limits` does not
fire under `-p`. Decision: read the last `rate_limit_event` in each
iteration's own stream (no extra probe call, no extra spend);
`remaining% = (1 - utilization) * 100`. Anything missing, non-numeric, or
outside 0-1 is unknown, and the loop stops (fail closed). The reader is one
function, `read_remaining_pct`, so it is swappable when the undocumented event
changes.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

_MISNAMED_PRIORITY_RE = re.compile(r"(critical|high|medium|low)-priority")
PRIORITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
UNLABELLED_RANK = 4
EXCLUDED_LABELS = frozenset({"epic", "initiative", "needs-grooming", "open-decision"})
ISSUE_LIMIT = 1000
DEFAULT_SESSION_LIMIT = 25.0
DEFAULT_TICKET_TIMEOUT_MIN = 45

_BLOCKED_BY_RE = re.compile(r"(?im)^[^\w#\n]*blocked by[^\w#\n]*(.*)$")
_PR_URL_RE = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+")


class BlockerLookupError(RuntimeError):
    """Every candidate was skipped because its blocker lookup failed."""


class DirtyTreeError(RuntimeError):
    """Tracked files have uncommitted changes, so a new branch is not independent."""


@dataclass
class RunResult:
    ok: bool
    pr_url: str | None
    stream: str  # claude's stdout; "" when claude never ran, partial on timeout


def _events(stream: str) -> Iterator[dict[str, Any]]:
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event  # pyright: ignore[reportUnknownMemberType]


def read_remaining_pct(stream: str) -> float | None:
    """Remaining five-hour allowance in percent, from the last `rate_limit_event`
    in a `claude -p --output-format stream-json --verbose` stream. None when it
    cannot be determined."""
    remaining: float | None = None
    for event in _events(stream):
        if event.get("type") != "rate_limit_event":
            continue
        util: Any
        try:
            util = event["rate_limit_info"]["unifiedWindows"]["five_hour"][
                "utilization"
            ]
        except (KeyError, TypeError):
            util = None
        remaining = None
        if isinstance(util, (int, float)) and not isinstance(util, bool):
            if 0 <= util <= 1:
                remaining = round((1 - util) * 100, 2)
    return remaining


def parse_result(stream: str) -> tuple[bool, str | None]:
    """(succeeded, last PR URL mentioned) from the stream's `result` event."""
    ok, url = False, None
    for event in _events(stream):
        if event.get("type") == "result":
            ok = event.get("is_error") is False
            urls = _PR_URL_RE.findall(str(event.get("result") or ""))
            url = urls[-1] if urls else None
    return ok, url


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
            if not is_blocked(repo, issue):
                ready.append(issue["number"])
        except (subprocess.CalledProcessError, ValueError, KeyError) as exc:
            failed += 1
            print(
                f"warning: blocker lookup failed for #{issue['number']}: {exc}",
                file=sys.stderr,
            )
    if failed and not ready:
        raise BlockerLookupError(f"blocker lookup failed for {failed} candidate(s)")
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


def run_ticket(n: int, timeout_min: int) -> RunResult:
    _git("fetch", "origin", check=True)
    if _tree_dirty():
        raise DirtyTreeError(f"tracked files changed before #{n}; refusing to branch")
    checkout = _git("checkout", "-b", f"bug-loop/{n}", "--no-track", "origin/main")
    if checkout.returncode:
        print(f"warning: #{n}: {checkout.stderr.strip()}", file=sys.stderr)
        return RunResult(False, None, "")
    try:
        proc = subprocess.run(  # nosec B603 B607
            [
                "claude",
                "-p",
                f"/ticket-pickup --ticket {n} --base origin/main",
                "--output-format",
                "stream-json",
                "--verbose",
            ],
            capture_output=True,
            text=True,
            timeout=timeout_min * 60,
        )
    except subprocess.TimeoutExpired as exc:
        partial = exc.stdout
        if isinstance(partial, bytes):
            partial = partial.decode(errors="replace")
        return RunResult(False, None, partial or "")
    ok, pr_url = parse_result(proc.stdout)
    # The agent's final text need not mention the PR; ask GitHub for the branch's.
    pr_url = pr_url or _pr_url_for_branch(f"bug-loop/{n}")
    return RunResult(ok and proc.returncode == 0, pr_url, proc.stdout)


def loop(
    select: Callable[[set[int]], int | None],
    run: Callable[[int], RunResult],
    read_usage: Callable[[str], float | None],
    session_limit: float,
    log: Callable[[str], None] = lambda line: print(line, flush=True),
) -> str:
    """Returns why it stopped: no-candidates, low-budget, or usage-unknown."""
    skipped: set[int] = set()
    while (n := select(skipped)) is not None:
        result = run(n)
        skipped.add(n)  # nothing is ever retried, success or failure
        remaining = read_usage(result.stream)
        shown = "unknown" if remaining is None else f"{remaining:g}%"
        status = "ok" if result.ok else "FAILED"
        log(f"#{n} {status} pr={result.pr_url or 'n/a'} remaining={shown}")
        if remaining is None:
            log("usage unknown — failing closed")
            return "usage-unknown"
        if remaining <= session_limit:
            return "low-budget"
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
        "five-hour session budget runs low.",
    )
    parser.add_argument(
        "--session-limit",
        type=_session_limit,
        default=DEFAULT_SESSION_LIMIT,
        metavar="PCT",
        help="stop at or below PCT of the five-hour allowance left (0-100, default 25)",
    )
    parser.add_argument(
        "--ticket-timeout",
        type=_positive_int,
        default=DEFAULT_TICKET_TIMEOUT_MIN,
        metavar="MIN",
        help="kill a ticket run after MIN minutes (default 45)",
    )
    args = parser.parse_args(argv)
    try:
        if _tree_dirty():
            raise DirtyTreeError("tracked files have uncommitted changes")
        repo = _out(
            "gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"
        ).strip()
        reason = loop(
            lambda skipped: select_next(repo, skipped),
            lambda n: run_ticket(n, args.ticket_timeout),
            read_remaining_pct,
            args.session_limit,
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
    except (BlockerLookupError, DirtyTreeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (json.JSONDecodeError, OSError) as exc:  # bad gh output, missing gh/claude
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"stopped: {reason}")
    return 2 if reason == "usage-unknown" else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
