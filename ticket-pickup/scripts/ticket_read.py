"""Deterministic ticket-read step for /ticket-pickup Phase 1: fetches the
ticket (and optional epic) via `gh issue view` and formats .context/ticket.md
directly — a fixed-format mechanical step that needs no model judgment, so it
runs as a plain script instead of a sub-agent dispatch (T4, issue #431)."""

import json
import os
import subprocess  # nosec B404
from collections.abc import Callable
from typing import Any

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


def format_ticket_md(
    ticket_number: int,
    ticket: dict[str, Any],
    epic_number: int | None = None,
    epic: dict[str, Any] | None = None,
) -> str:
    """Preserve the exact format the Phase 1 sub-agent prompt previously
    produced: `# Ticket: #<N> — <title>\\n\\n<body>\\n`, with an `# Epic: ...`
    section and a `---` separator prepended when an epic is present. Bodies
    are transcribed verbatim — never summarized or reformatted."""
    sections = []
    if epic is not None:
        epic_body = epic["body"].rstrip("\n")
        sections.append(f"# Epic: #{epic_number} — {epic['title']}\n\n{epic_body}")
    ticket_body = ticket["body"].rstrip("\n")
    sections.append(
        f"# Ticket: #{ticket_number} — {ticket['title']}\n\n{ticket_body}"
    )
    return "\n\n---\n\n".join(sections) + "\n"


def main(argv: list[str] | None = None) -> int:
    import argparse
    import pathlib

    parser = argparse.ArgumentParser(prog="ticket_read")
    parser.add_argument("--ticket", required=True, type=int)
    parser.add_argument("--epic", type=int, default=None)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--out", default=".context/ticket.md")
    args = parser.parse_args(argv)

    try:
        ticket = fetch_issue(args.ticket, args.repo, _default_run_shell)
        epic = (
            fetch_issue(args.epic, args.repo, _default_run_shell) if args.epic else None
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
