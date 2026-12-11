"""Recurrence-comment counting and priority-promotion decision for
ticket-pickup's --improve-review filing path (ticket #474).

Counting recurrence comments and deciding whether to promote a label or
reopen an issue is deterministic and must not be an LLM judgment call — the
Opus sub-agent in SKILL.md's siblings 2a/2b calls `record` once it has
already judged that a search hit is a genuine match. Mirrors loop_tier.py's
shape: pure decision functions + a thin CLI, no state beyond the target
GitHub issue itself."""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404
import sys
from collections.abc import Callable
from typing import Any

MARKER = "<!-- ticket-pickup:recurrence -->"
PROMOTION_THRESHOLD = 2
# Priorities this tool will never overwrite. Both the promote path and the
# reopen path consult this same tuple: they each want to *set* a priority
# (high, medium) that is at or below one a human may already have set
# deliberately, and a shared constant is what stops the two from drifting
# apart and re-opening the demotion hole on only one of them.
PROTECTED_PRIORITIES = ("priority: high", "priority: critical")
_SHELL_TIMEOUT_SECONDS = 30


def count_recurrences(comment_bodies: list[str]) -> int:
    return sum(1 for b in comment_bodies if MARKER in b)


def own_comment_bodies(comments: list[dict], actor_login: str) -> list[str]:
    """Filter to bodies of comments authored by `actor_login`. The marker
    string is public (it appears in every recurrence comment the tool
    itself posts), so counting any comment that merely contains it would
    let a third-party commenter spoof recurrences on a public issue tracker
    and force a priority promotion or reopen. `actor_login` is the GitHub
    identity `record_recurrence` runs as (the same one that will post the
    next comment), so only comments this tool itself posted count."""
    return [
        c.get("body", "")
        for c in comments
        if (c.get("author") or {}).get("login") == actor_login
    ]


def decide_action(
    *,
    new_count: int,
    is_closed: bool,
    has_decline_label: bool,
    current_priority: str | None = None,
) -> str:
    """Closed wontfix/duplicate: stays closed on the first recurrence,
    reopens at priority: medium on the second (one recurrence after a
    decline is noise; two means the triage call was wrong) — deliberately
    medium, not high, since reopening is a re-triage, not a promotion.
    Closed without a decline label: always "none", regardless of count —
    out of scope for both promotion and reopening.
    Otherwise (open issues): promote medium -> high once 2 recurrence
    comments exist.

    Neither path ever *lowers* priority. An issue a human already triaged to
    one of PROTECTED_PRIORITIES keeps it: swapping critical for high (or, on
    the reopen path, for medium) would silently undo a deliberate
    escalation, and auto-promotion past high is a human call (the ticket's
    explicit out-of-scope). On the open path that means no action at all; on
    the reopen path the reopen still has to happen, so the guard lives at
    the mutation instead — see record_recurrence."""
    if is_closed:
        if not has_decline_label:
            return "none"
        return "reopen-medium" if new_count >= PROMOTION_THRESHOLD else "none"
    if new_count < PROMOTION_THRESHOLD:
        return "none"
    if current_priority in PROTECTED_PRIORITIES:
        return "none"
    return "promote-high"


def build_comment_body(*, pr_url: str, source_url: str, date: str) -> str:
    return (
        f"{MARKER}\n"
        "Recurrence detected by `/ticket-pickup --improve-review`.\n"
        f"- PR: {pr_url}\n"
        f"- Source: {source_url}\n"
        f"- Date: {date}"
    )


def _default_run_shell(cmd: list[str]) -> str:
    """Mirrors breakdown.py's _default_run_shell (same timeout/env/raise
    contract) — duplicated rather than imported for the same reason
    breakdown.py duplicates dag.py's: no cross-script import convention in
    this scripts tree."""
    try:
        result = subprocess.run(  # nosec B603 B607
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_SHELL_TIMEOUT_SECONDS,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Command {cmd} timed out after {_SHELL_TIMEOUT_SECONDS}s"
        ) from exc
    except OSError as exc:
        raise RuntimeError(f"Command {cmd} could not be run: {exc}") from exc
    if result.returncode != 0:
        raise RuntimeError(
            f"Command {cmd} failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    return result.stdout


def record_recurrence(
    *,
    issue: int,
    repo: str,
    pr_url: str,
    source_url: str,
    date: str,
    tmp_dir: str,
    run_shell: Callable[[list[str]], str] = _default_run_shell,
) -> dict[str, Any]:
    """Fetch current issue state, post the recurrence comment, and apply
    whatever label/reopen action decide_action() returns. Body goes via
    --body-file (never inline -{body}) even though this script constructs
    the body itself, not the LLM — pr_url/source_url originate from the
    sub-agent's own PR/comment context and are not guaranteed shell-safe.

    # ponytail: read-modify-write against live GitHub state with no
    # locking — assumes sequential --improve-review runs against a given
    # issue. Two concurrent runs touching the same issue close together
    # could both read the same pre-existing comment count and double-post
    # or double-promote. Upgrade path if that ever matters: an
    # optimistic-concurrency check (re-fetch and compare comment count
    # immediately before mutating) rather than a lock."""
    raw = run_shell(
        [
            "gh",
            "issue",
            "view",
            str(issue),
            "--repo",
            repo,
            "--json",
            "state,labels,comments",
        ]
    )
    data = json.loads(raw)
    labels = {label_obj["name"] for label_obj in data.get("labels", [])}
    is_closed = data["state"] == "CLOSED"
    has_decline_label = bool(labels & {"wontfix", "duplicate"})

    if is_closed and not has_decline_label:
        # Closed-as-completed (or any other closed reason) is out of scope
        # for both promotion and reopening — enforced here, not just in the
        # SKILL.md prose, so a misread of the branching there can't reach
        # this far. No mutation happens on this path, so there is nothing to
        # protect against a spoofed comment count and no need for the
        # identity lookup below.
        return {
            "issue": issue,
            "recurrence_count": count_recurrences(
                [c["body"] for c in data.get("comments", [])]
            ),
            "action": "none",
        }

    # Whichever priority label the issue actually carries today. Read rather
    # than assumed for two reasons: it is removed alongside the new one below
    # (a hardcoded `--remove-label "priority: medium"` would leave an issue
    # wearing two priority labels at once), and it is what PROTECTED_PRIORITIES
    # is checked against so a human escalation is never overwritten.
    current_priority = next(
        (label for label in labels if label.startswith("priority: ")), None
    )

    actor_login = run_shell(["gh", "api", "user", "--jq", ".login"]).strip()
    bodies = own_comment_bodies(data.get("comments", []), actor_login)
    new_count = count_recurrences(bodies) + 1
    action = decide_action(
        new_count=new_count,
        is_closed=is_closed,
        has_decline_label=has_decline_label,
        current_priority=current_priority,
    )

    os.makedirs(tmp_dir, exist_ok=True)
    comment_path = os.path.join(tmp_dir, f"recurrence-comment-{issue}.md")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(comment_path, flags, 0o600), "w", encoding="utf-8") as f:
        f.write(build_comment_body(pr_url=pr_url, source_url=source_url, date=date))
    run_shell(
        [
            "gh",
            "issue",
            "comment",
            str(issue),
            "--repo",
            repo,
            "--body-file",
            comment_path,
        ]
    )

    if action == "promote-high":
        # decide_action already refused to return promote-high for a
        # PROTECTED_PRIORITIES issue, so anything here is genuinely below high.
        cmd = ["gh", "issue", "edit", str(issue), "--repo", repo]
        if current_priority:
            cmd += ["--remove-label", current_priority]
        run_shell(cmd + ["--add-label", "priority: high"])
    elif action == "reopen-medium":
        cmd = ["gh", "issue", "edit", str(issue), "--repo", repo]
        # Same "never lower a human-set priority" rule as the promote path
        # (PROTECTED_PRIORITIES) — the drop is worse here (critical -> medium),
        # and reopening a declined issue is no reason to undo an escalation.
        # The reopen itself still happens either way, which is why this guard
        # is on the label swap rather than on the action.
        set_priority = (
            []
            if current_priority in PROTECTED_PRIORITIES
            else ["--add-label", "priority: medium"]
        )
        if set_priority and current_priority and current_priority != "priority: medium":
            cmd += ["--remove-label", current_priority]
        # Drop the decline label too. An *open* issue still labelled wontfix
        # or duplicate is a self-contradicting state, and it falls out of the
        # "open work" queries those labels are normally filtered from — which
        # defeats the whole point of reopening it. This is also what
        # guarantees `cmd` is never a bare `gh issue edit` with no operands:
        # reopen-medium implies has_decline_label.
        for decline in sorted(labels & {"wontfix", "duplicate"}):
            cmd += ["--remove-label", decline]
        # Reopen BEFORE the label edit, not after. These are two calls with no
        # transaction between them, and SKILL.md forbids an automatic retry, so
        # one of them will eventually land without the other. Reopening last
        # would leave the issue CLOSED with its decline label already stripped
        # — the one state this script's own early return treats as permanently
        # out of scope, so the gap could never be recorded again. This order
        # fails the other way instead: OPEN but still labelled wontfix — also
        # wrong, but visibly so, and still reachable by every later run (the
        # open promote path does not shed the stale decline label on its own,
        # so it needs the manual reconciliation SKILL.md already asks for).
        run_shell(["gh", "issue", "reopen", str(issue), "--repo", repo])
        run_shell(cmd + set_priority)

    return {"issue": issue, "recurrence_count": new_count, "action": action}


def build_parser() -> argparse.ArgumentParser:
    """Public so test_structural_regression.py can pin SKILL.md's invocation
    prose to the real flag set — the prose is the only thing that ever calls
    this script, so a rename here that misses SKILL.md breaks the live flow
    with a fully green suite."""
    parser = argparse.ArgumentParser(prog="recurrence")
    p = parser.add_argument
    p("--issue", required=True, type=int)
    p("--repo", required=True)
    p("--pr-url", required=True)
    p("--source-url", required=True)
    p("--date", required=True)
    p("--tmp-dir", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        result = record_recurrence(
            issue=args.issue,
            repo=args.repo,
            pr_url=args.pr_url,
            source_url=args.source_url,
            date=args.date,
            tmp_dir=args.tmp_dir,
        )
        print(json.dumps(result))
        return 0
    except Exception as exc:  # noqa: BLE001 — never-crash backstop, mirrors loop_tier.main
        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
