"""CI, merge-state and ready gates for /ticket-pickup. `ci` and `merge-state` print
one word; `ready` prints `ready` or `not ready: <reasons>`. On any error prints
`unavailable` and exits 1. Must run from the repo root on the PR's branch."""

import argparse
import json
import subprocess  # nosec B404
import sys
import time
from typing import Any
from urllib.parse import quote

CI_WAIT_MINUTES = 20
POLL_SECONDS = 15
_CALL_TIMEOUT_SECONDS = 60
_MAX_POLL_ERRORS = 3
_HEAD_POLL_ATTEMPTS = 3


def _shell(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # nosec B603
        argv, capture_output=True, text=True, timeout=_CALL_TIMEOUT_SECONDS
    )


def _error(argv: list[str], result: subprocess.CompletedProcess[str]) -> RuntimeError:
    return RuntimeError(
        f"{' '.join(argv[:3])} exited {result.returncode}: {result.stderr.strip()}"
    )


def _out(run_shell, argv: list[str]) -> str:
    result = run_shell(argv)
    if result.returncode != 0:
        raise _error(argv, result)
    return result.stdout.strip()


def _pr(repo: str, branch: str, run_shell) -> dict[str, Any]:
    argv = ["gh", "pr", "view", branch, "--repo", repo]
    return json.loads(
        _out(run_shell, [*argv, "--json", "baseRefName,headRefOid,isDraft"])
    )


def _required_contexts(repo: str, base: str, run_shell) -> set[str]:
    base = quote(base, safe="")
    rules = _out(
        run_shell,
        [
            "gh",
            "api",
            "--paginate",
            f"repos/{repo}/rules/branches/{base}",
            "--jq",
            '.[] | if .type=="required_status_checks"'
            " then .parameters.required_status_checks[].context"
            ' elif .type=="workflows"'
            ' then "::workflow " + .parameters.workflows[].path else empty end',
        ],
    )
    # No `?` in the filter: a missing key must fail rather than read as "none".
    classic = _out(
        run_shell,
        [
            "gh",
            "api",
            f"repos/{repo}/branches/{base}",
            "--jq",
            ".protection.required_status_checks.contexts[]",
        ],
    )
    # Required workflows name files, not checks, so their result can't be gated.
    if "::workflow " in rules:
        raise ValueError(f"required workflows are not supported: {rules}")
    return {line for line in f"{rules}\n{classic}".splitlines() if line}


def _poll(repo: str, branch: str, run_shell) -> list[dict[str, str]] | None:
    # None means pending: GitHub has nothing for HEAD yet.
    head = _out(run_shell, ["git", "rev-parse", "HEAD"])
    pr_head = _pr(repo, branch, run_shell)["headRefOid"]
    if pr_head != head:
        ref = f"refs/heads/{branch}"
        remote = _out(run_shell, ["git", "ls-remote", "origin", ref]).split()
        if remote[:1] == [head]:
            return None
        # Not a RuntimeError: an unpushed HEAD must not be retried.
        sha = remote[0] if remote else "missing"
        raise ValueError(f"origin/{branch} is {sha}, local HEAD is {head}")
    argv = ["gh", "pr", "checks", branch, "--repo", repo]
    result = run_shell([*argv, "--required", "--json", "name,bucket"])
    # gh exits non-zero for pending or failed checks but still prints the JSON.
    if not result.stdout.strip() and "checks reported" in result.stderr:
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        raise _error(argv, result) from None


def ci(
    repo: str, branch: str, run_shell=_shell, sleep=time.sleep, clock=time.monotonic
) -> str:
    deadline = clock() + CI_WAIT_MINUTES * 60
    pr = _pr(repo, branch, run_shell)
    required = _required_contexts(repo, pr["baseRefName"], run_shell)
    if not required:
        return "none"
    outstanding = sorted(required)
    errors = 0
    while True:
        try:
            checks = _poll(repo, branch, run_shell)
            errors = 0
        except (RuntimeError, subprocess.TimeoutExpired):
            errors += 1
            if errors >= _MAX_POLL_ERRORS:
                raise
            checks = None
        if checks is not None:
            failed = [c["name"] for c in checks if c["bucket"] in ("fail", "cancel")]
            if failed:
                print(f"failing: {', '.join(failed)}", file=sys.stderr)
                return "failed"
            skipped = sorted(
                {c["name"] for c in checks if c["bucket"] == "skipping"} & required
            )
            # A job that skips drafts has not run, and waiting won't start it.
            if skipped and pr["isDraft"]:
                print(f"skipped on draft: {', '.join(skipped)}", file=sys.stderr)
                return "inconclusive"
            reported = {c["name"] for c in checks}
            unfinished = {
                c["name"] for c in checks if c["bucket"] not in ("pass", "skipping")
            }
            outstanding = sorted(required - reported | required & unfinished)
            if not outstanding:
                return "passed"
        if clock() >= deadline:
            print(f"pending or missing: {', '.join(outstanding)}", file=sys.stderr)
            return "inconclusive"
        sleep(POLL_SECONDS)


def merge_state(repo: str, branch: str, run_shell=_shell) -> str:
    base = _pr(repo, branch, run_shell)["baseRefName"]
    # Empty --refmap keeps the fetch from moving origin/<base>.
    fetch = ["git", "fetch", "--quiet", "--no-tags", "--refmap=", "origin"]
    _out(run_shell, [*fetch, f"refs/heads/{base}"])
    argv = ["git", "merge-base", "--is-ancestor", "FETCH_HEAD", "HEAD"]
    result = run_shell(argv)
    if result.returncode not in (0, 1):
        raise _error(argv, result)
    return "stale" if result.returncode else "up-to-date"


def ready(
    repo: str,
    branch: str,
    ci_word: str,
    merge_word: str,
    open_criteria: int | None,
    run_shell=_shell,
    sleep=time.sleep,
    open_findings: int | None = None,
    web_failed: bool = False,
) -> str:
    reasons = []
    if open_criteria is None:
        reasons.append("acceptance result is unavailable")
    elif open_criteria:
        reasons.append(f"criteria not met: {open_criteria}")
    if open_findings:
        reasons.append(f"loop review findings open: {open_findings}")
    if web_failed:
        reasons.append("web check failed")
    if ci_word not in ("passed", "none"):
        reasons.append(f"CI is {ci_word}")
    if merge_word != "up-to-date":
        reasons.append(f"merge state is {merge_word}")
    if _out(run_shell, ["git", "status", "--porcelain", "--untracked-files=all"]):
        reasons.append("working tree is not clean")
    head = _out(run_shell, ["git", "rev-parse", "HEAD"])
    # GitHub can lag a push before the PR shows the new head.
    for attempt in range(_HEAD_POLL_ATTEMPTS):
        if attempt:
            sleep(POLL_SECONDS)
        if _pr(repo, branch, run_shell)["headRefOid"] == head:
            break
    else:
        reasons.append("local HEAD is not the PR head")
    if reasons:
        return f"not ready: {'; '.join(reasons)}"
    _out(run_shell, ["gh", "pr", "ready", branch, "--repo", repo])
    return "ready"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["ci", "merge-state", "ready"])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--ci", default="unavailable")
    parser.add_argument("--merge-state", default="unavailable")
    parser.add_argument("--open-criteria", type=int)
    parser.add_argument("--open-findings", type=int)
    parser.add_argument("--web-failed", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "ready":
            word = ready(
                args.repo,
                args.branch,
                args.ci,
                args.merge_state,
                args.open_criteria,
                run_shell=_shell,
                open_findings=args.open_findings,
                web_failed=args.web_failed,
            )
        else:
            gate = ci if args.command == "ci" else merge_state
            word = gate(args.repo, args.branch, run_shell=_shell)
    except Exception as exc:
        print(str(exc) or type(exc).__name__, file=sys.stderr)
        print("unavailable")
        return 1
    print(word)
    return 0


if __name__ == "__main__":
    sys.exit(main())
