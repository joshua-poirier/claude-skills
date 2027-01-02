"""CI and merge-state gate for /ticket-pickup. Prints one word; on any error
prints `unavailable` and exits 1. Must run from the repo root on the PR's branch."""

import argparse
import json
import subprocess  # nosec B404
import sys
import time
from urllib.parse import quote

CI_WAIT_MINUTES = 20
POLL_SECONDS = 15
_CALL_TIMEOUT_SECONDS = 60
_MAX_POLL_ERRORS = 3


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


def _pr(repo: str, branch: str, run_shell) -> dict[str, str]:
    argv = ["gh", "pr", "view", branch, "--repo", repo]
    return json.loads(_out(run_shell, [*argv, "--json", "baseRefName,headRefOid"]))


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
    base = _pr(repo, branch, run_shell)["baseRefName"]
    required = _required_contexts(repo, base, run_shell)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["ci", "merge-state"])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--branch", required=True)
    args = parser.parse_args(argv)
    gate = ci if args.command == "ci" else merge_state
    try:
        word = gate(args.repo, args.branch, run_shell=_shell)
    except Exception as exc:
        print(str(exc) or type(exc).__name__, file=sys.stderr)
        print("unavailable")
        return 1
    print(word)
    return 0


if __name__ == "__main__":
    sys.exit(main())
