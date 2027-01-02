"""Request a GitHub Copilot review on a PR, wait for it and fetch its comments."""

import argparse
import json
import math
import re
import sys
import time

from build_self_improvement import _load_arrays, _write
from redact_secrets import redact
from ticket_read import _default_run_shell

BOT_LOGIN = "copilot-pull-request-reviewer[bot]"
# Anchored so a real review that only quotes the phrase does not match.
_NOTICE = re.compile(r"Copilot\b[^\n]*unable to review", re.IGNORECASE)
_MUTATION = """mutation($pr: ID!) {
  requestCopilotCodeReview(input: {pullRequestId: $pr}) {
    success
    failureReason
  }
}"""


def request(pr: int, repo: str, run_shell) -> dict:
    try:
        node_id = json.loads(run_shell(["gh", "api", f"repos/{repo}/pulls/{pr}"]))[
            "node_id"
        ]
        raw = run_shell(
            [
                "gh",
                "api",
                "graphql",
                "-f",
                f"query={_MUTATION}",
                "-f",
                f"pr={node_id}",
            ]
        )
    except RuntimeError as exc:
        return {"status": "unavailable", "reason": redact(str(exc))}
    result = json.loads(raw)["data"]["requestCopilotCodeReview"]
    failure = result["failureReason"]
    if result["success"] or failure == "REQUEST_CONFLICT":
        return {"status": "requested"}
    return {
        "status": "unavailable",
        "reason": redact(failure or "no failureReason given"),
    }


def wait(
    pr: int,
    repo: str,
    run_shell,
    timeout: float = 900,
    interval: float = 30,
    sleep=time.sleep,
    clock=time.monotonic,
) -> dict:
    deadline = clock() + timeout
    while True:
        error = notice = None
        try:
            pull = json.loads(run_shell(["gh", "api", f"repos/{repo}/pulls/{pr}"]))
            head = pull["head"]["sha"]
            reviews = _load_arrays(
                run_shell(
                    [
                        "gh",
                        "api",
                        "--paginate",
                        f"repos/{repo}/pulls/{pr}/reviews?per_page=100",
                    ]
                )
            )
            on_head = [
                r
                for r in reviews
                if (r.get("user") or {}).get("login") == BOT_LOGIN
                and r.get("commit_id") == head
            ]
            if on_head:
                latest = max(on_head, key=lambda r: r["id"])
                body = latest.get("body") or ""
                # A notice may predate a re-request on the same commit, so keep polling.
                if _NOTICE.match(body):
                    notice = redact(body)
                else:
                    return {
                        "status": "reviewed",
                        "review_id": latest["id"],
                        "head_sha": head,
                    }
        except (RuntimeError, ValueError) as exc:
            error = redact(str(exc))
        remaining = deadline - clock()
        if remaining <= 0:
            return {"status": "timeout", "reason": error or notice}
        sleep(min(interval, remaining))


def fetch(pr: int, repo: str, review_id: int, out: str, run_shell) -> dict:
    comments = _load_arrays(
        run_shell(
            [
                "gh",
                "api",
                "--paginate",
                f"repos/{repo}/pulls/{pr}/comments?per_page=100",
            ]
        )
    )
    items = [
        {
            "id": c["id"],
            "path": c["path"],
            "line": None
            if c.get("subject_type") == "file"
            else c["line"]
            if c["line"] is not None
            else c["original_line"],
            "body": redact(c["body"]),
        }
        for c in comments
        if c["pull_request_review_id"] == review_id
    ]
    _write(out, json.dumps(items))
    return {"status": "fetched", "count": len(items), "path": out}


def _seconds(raw: str) -> float:
    value = float(raw)
    if not math.isfinite(value):
        raise argparse.ArgumentTypeError("must be finite")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="copilot_review")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("request", "wait", "fetch"):
        command = commands.add_parser(name)
        command.add_argument("--pr", required=True, type=int)
        command.add_argument("--repo", required=True)
    commands.choices["wait"].add_argument("--timeout", type=_seconds, default=900)
    commands.choices["fetch"].add_argument("--review-id", required=True, type=int)
    commands.choices["fetch"].add_argument("--out", required=True)
    args = parser.parse_args(argv)

    try:
        if args.command == "request":
            result = request(args.pr, args.repo, _default_run_shell)
        elif args.command == "wait":
            result = wait(args.pr, args.repo, _default_run_shell, args.timeout)
        else:
            result = fetch(
                args.pr, args.repo, args.review_id, args.out, _default_run_shell
            )
    except Exception as exc:  # noqa: BLE001 — never-crash backstop, mirrors ticket_read.main
        reason = redact(f"{type(exc).__name__}: {exc}")
        print(json.dumps({"status": "failed", "reason": reason}))
        return 1

    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
