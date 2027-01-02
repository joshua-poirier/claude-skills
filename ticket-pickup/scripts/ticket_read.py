"""Deterministic ticket-read step for /ticket-pickup Phase 1: fetches the
ticket (and optional epic) via `gh issue view`, or from Jira with `--source
jira`, and formats .context/ticket.md directly — a fixed-format mechanical step
that needs no model judgment, so it runs as a plain script instead of a
sub-agent dispatch (T4, issue #431)."""

import argparse
import json
import os
import pathlib
import subprocess  # nosec B404
from collections.abc import Callable
from typing import Any

import jira_api

_SHELL_TIMEOUT_SECONDS = 60


def _default_run_shell(cmd: list[str]) -> str:
    try:
        result = subprocess.run(  # nosec B603 B607
            cmd,
            capture_output=True,
            text=True,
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


def fetch_issue(
    number: int, repo: str, run_shell: Callable[[list[str]], str]
) -> dict[str, Any]:
    output = run_shell(
        ["gh", "issue", "view", str(number), "--repo", repo, "--json", "title,body"]
    )
    return json.loads(output)


def parse_ticket(raw: str, source: str, flag: str = "--source") -> int | str:
    if source == "jira":
        return jira_api.normalize_key(raw)
    try:
        number = int(raw)
    except ValueError:
        number = 0
    if number > 0:
        return number
    message = f"ticket number must be a positive integer, got '{raw}'"
    try:
        jira_api.normalize_key(raw)
    except ValueError:
        raise ValueError(message) from None
    raise ValueError(f"{message} (for a Jira ticket, pass {flag} jira)")


def label(number: int | str | None) -> str:
    return f"#{number}" if isinstance(number, int) else str(number)


def format_ticket_md(
    ticket_number: int | str,
    ticket: dict[str, Any],
    epic_number: int | str | None = None,
    epic: dict[str, Any] | None = None,
) -> str:
    """Format: `# Ticket: #<N> — <title>\\n\\n<body>\\n`, with an `# Epic: ...`
    section and a `---` separator prepended when an epic is present. Jira keys
    get no `#`. Bodies are transcribed verbatim — never summarized or
    reformatted."""
    sections = []
    if epic is not None:
        epic_body = epic["body"].rstrip("\n")
        sections.append(
            f"# Epic: {label(epic_number)} — {epic['title']}\n\n{epic_body}"
        )
    ticket_body = ticket["body"].rstrip("\n")
    sections.append(
        f"# Ticket: {label(ticket_number)} — {ticket['title']}\n\n{ticket_body}"
    )
    return "\n\n---\n\n".join(sections) + "\n"


def _issue_number(parser: argparse.ArgumentParser, flag: str, value: str) -> int:
    try:
        return int(value)
    except ValueError:
        message = f"argument {flag}: invalid int value: {value!r}"
    try:
        jira_api.normalize_key(value)
    except ValueError:
        parser.error(message)
    parser.error(f"{message} (for a Jira ticket, pass --source jira)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ticket_read")
    parser.add_argument("--ticket", required=True)
    parser.add_argument("--epic", default=None)
    parser.add_argument("--repo")
    parser.add_argument("--source", choices=["github", "jira"], default="github")
    parser.add_argument("--out", default=".context/ticket.md")
    args = parser.parse_args(argv)
    if args.source == "github":
        args.ticket = _issue_number(parser, "--ticket", args.ticket)
        if args.epic is not None:
            args.epic = _issue_number(parser, "--epic", args.epic)
        if args.repo is None:
            parser.error("the following arguments are required: --repo")

    try:
        if args.source == "jira":
            args.ticket = jira_api.normalize_key(str(args.ticket))
            if args.epic is not None:
                args.epic = jira_api.normalize_key(str(args.epic))
            ticket = jira_api.get_issue(args.ticket)
            epic = jira_api.get_issue(args.epic) if args.epic is not None else None
        else:
            ticket = fetch_issue(args.ticket, args.repo, _default_run_shell)
            epic = (
                fetch_issue(args.epic, args.repo, _default_run_shell)
                if args.epic is not None
                else None
            )
        content = format_ticket_md(args.ticket, ticket, args.epic, epic)
        pathlib.Path(args.out).write_text(content)
    except Exception as exc:  # noqa: BLE001 — never-crash backstop, mirrors auto_commit.main
        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}))
        return 1

    print(json.dumps({"status": "success", "path": args.out}))
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
