"""Deterministic archive step for /ticket-pickup Phase 3: posts the
implementation plan as a GitHub issue comment, splitting into sequential part
files when it exceeds GitHub's per-comment character limit. A fixed-format
mechanical step that needs no model judgment, so it runs as a plain script
instead of a sub-agent dispatch (T4, issue #431). Archiving is best-effort —
callers treat any failure here as a warning, never a gate."""

import json
import os
import pathlib
import subprocess  # nosec B404
from collections.abc import Callable
from typing import Any

_SHELL_TIMEOUT_SECONDS = 60
MAX_COMMENT_CHARS = 65000  # margin under GitHub's 65,536-char hard limit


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


def split_plan(text: str, max_chars: int = MAX_COMMENT_CHARS) -> list[str]:
    """Split text into <=max_chars chunks on line boundaries, so a chunk
    never cuts a markdown line in half. A single line longer than max_chars
    (pathological for real plan markdown) is hard-split by raw character
    count as a last resort — ponytail: naive, fine because plan lines never
    approach this length in practice; revisit if that changes."""
    if len(text) <= max_chars:
        return [text]
    chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        while len(line) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:max_chars])
            line = line[max_chars:]
        if current and len(current) + len(line) > max_chars:
            chunks.append(current)
            current = ""
        current += line
    if current:
        chunks.append(current)
    return chunks


def format_part(chunk: str, part_num: int, total_parts: int) -> str:
    return f"Implementation Plan (part {part_num}/{total_parts}):\n\n{chunk}"


def post_plan(
    ticket: int,
    repo: str,
    plan_path: str,
    run_shell: Callable[[list[str]], str],
    tmp_dir: str = ".context",
    max_chars: int = MAX_COMMENT_CHARS,
) -> dict[str, Any]:
    """Post plan_path as one or more issue comments on `ticket`. Never raises —
    archiving is informational, not a gate, so every failure resolves to a
    fail-soft {"status": "failed", "error": ...} dict for the caller to warn
    and continue on."""
    try:
        text = pathlib.Path(plan_path).read_text()
        chunks = split_plan(text, max_chars)
        urls = []
        if len(chunks) == 1:
            url = run_shell(
                [
                    "gh",
                    "issue",
                    "comment",
                    str(ticket),
                    "--repo",
                    repo,
                    "--body-file",
                    plan_path,
                ]
            ).strip()
            urls.append(url)
        else:
            total = len(chunks)
            # ponytail: doesn't clean up plan-part-N.md files left over from a
            # prior, larger split in this tmp_dir — harmless (each comment
            # post is content-addressed by URL, not by leftover file), add a
            # glob-and-remove pass here if stale parts ever cause confusion
            # during manual debugging.
            for i, chunk in enumerate(chunks, start=1):
                part_path = str(pathlib.Path(tmp_dir) / f"plan-part-{i}.md")
                pathlib.Path(part_path).write_text(format_part(chunk, i, total))
                url = run_shell(
                    [
                        "gh",
                        "issue",
                        "comment",
                        str(ticket),
                        "--repo",
                        repo,
                        "--body-file",
                        part_path,
                    ]
                ).strip()
                urls.append(url)
        return {"status": "success", "urls": urls}
    except Exception as exc:  # noqa: BLE001 — archiving is best-effort, never raises
        return {"status": "failed", "error": str(exc)}


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="archive_plan")
    parser.add_argument("--ticket", required=True, type=int)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--plan-file", required=True)
    parser.add_argument("--tmp-dir", default=".context")
    args = parser.parse_args(argv)

    result = post_plan(
        args.ticket, args.repo, args.plan_file, _default_run_shell, args.tmp_dir
    )
    print(json.dumps(result))
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    import sys

    sys.exit(main())
