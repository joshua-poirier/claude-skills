import os
import re
import subprocess  # nosec B404
from collections.abc import Callable
from functools import partial
from typing import Any

# Generous because this wraps `git commit`, which runs the repo's pre-commit
# hooks — hook suites (linters, type checkers, cold-cache env installs)
# routinely take minutes, and a mid-hook kill surfaces as a spurious `failed`
# that halts the unattended Phase 5 loop.
_SHELL_TIMEOUT_SECONDS = 300
# Strips userinfo (e.g. https://user:token@host/...) that git may echo back in
# stderr for a failing remote operation, before it lands in the JSON `error`
# field a caller may post to a PR comment.
_URL_USERINFO_RE = re.compile(r"://[^/@\s]+@")


def _redact(text: str) -> str:
    return _URL_USERINFO_RE.sub("://", text)


def _default_run_shell(cmd: list[str], cwd: str = ".") -> str:
    try:
        result = subprocess.run(  # nosec B603 B607
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=_SHELL_TIMEOUT_SECONDS,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Command {_redact(str(cmd))} timed out after {_SHELL_TIMEOUT_SECONDS}s"
        ) from exc
    except OSError as exc:
        # e.g. git missing from PATH, or cwd not a directory — keep the
        # fail-soft contract (JSON report, never a raw traceback).
        raise RuntimeError(
            f"Command {_redact(str(cmd))} could not be run: {_redact(str(exc))}"
        ) from exc
    if result.returncode != 0:
        raise RuntimeError(
            f"Command {_redact(str(cmd))} failed (exit {result.returncode}): "
            f"{_redact(result.stderr.strip())}"
        )
    return result.stdout.rstrip("\n")


def has_staged_changes(run_shell: Callable[[list[str]], str]) -> bool:
    return bool(run_shell(["git", "diff", "--cached", "--name-only"]).strip())


def commit_with_retry(
    message_file: str, run_shell: Callable[[list[str]], str]
) -> dict[str, Any]:
    """Commit staged changes, message read from message_file via `git commit -F`.

    On the first commit failure (most commonly a pre-commit hook that reformats
    files in place and exits non-zero), re-stage exactly the files that were
    staged for this commit — never the whole working tree, since an unattended
    Phase 5 loop could otherwise sweep up and commit unrelated modified-but-unstaged
    tracked files — and retry exactly once. Reports failure instead of raising so
    the caller can decide whether a still-failing commit is fatal.

    The retry fires on any commit failure, not only a hook rejection (e.g. a
    missing git identity config would also trigger one retry attempt). This is
    a deliberate simplification: the retry is a cheap, idempotent no-op for
    non-hook failures (re-staging already-staged paths changes nothing), and
    the real underlying error is always surfaced in `error` if the second
    attempt also fails."""
    try:
        # -z: NUL-separated, unquoted paths. Without it git quote-escapes
        # non-ASCII/special filenames (core.quotepath), and re-staging the
        # escaped string fails with "pathspec did not match".
        staged_output = run_shell(["git", "diff", "--cached", "--name-only", "-z"])
    except RuntimeError as exc:
        return {
            "status": "failed",
            "stage": "staged_check",
            "retried": False,
            "error": str(exc),
        }
    staged_files = [path for path in staged_output.split("\0") if path]
    if not staged_files:
        return {"status": "noop", "reason": "nothing staged to commit"}

    try:
        run_shell(["git", "commit", "-F", message_file])
        retried = False
    except RuntimeError:
        # A failed `git commit` never touches the index, so the index still
        # holds exactly the files originally staged for this commit — safe
        # to re-stage those same paths (now containing the hook's in-place
        # fixes) without sweeping in unrelated working-tree changes.
        try:
            run_shell(["git", "add", "--", *staged_files])
        except RuntimeError as exc:
            return {
                "status": "failed",
                "stage": "restage",
                "retried": False,
                "error": str(exc),
            }
        try:
            run_shell(["git", "commit", "-F", message_file])
            retried = True
        except RuntimeError as second_error:
            return {
                "status": "failed",
                "stage": "commit",
                "retried": True,
                "error": str(second_error),
            }

    # The commit itself already succeeded above — a failure here only means we
    # couldn't look up its SHA, not that the commit didn't happen. Report
    # "committed" regardless (sha=None on lookup failure) so the caller still
    # proceeds to push instead of treating a real commit as a failure/noop.
    try:
        sha = run_shell(["git", "rev-parse", "HEAD"]).strip()
    except RuntimeError:
        sha = None
    return {"status": "committed", "sha": sha, "retried": retried}


def push(run_shell: Callable[[list[str]], str]) -> dict[str, Any]:
    try:
        run_shell(["git", "push"])
        return {"status": "pushed"}
    except RuntimeError as exc:
        return {"status": "failed", "stage": "push", "error": str(exc)}


def auto_commit(
    message_file: str,
    run_shell: Callable[[list[str]], str] | None = None,
    push_after: bool = True,
    repo_root: str = ".",
) -> dict[str, Any]:
    """Full commit+push sequence: commit_with_retry, then push if requested.

    Fails soft throughout: a failure at any stage returns a dict describing
    what failed rather than raising, so the caller (an unattended sub-agent
    loop) can decide whether to treat it as fatal instead of silently
    proceeding as though the commit landed.

    `repo_root` only takes effect when `run_shell` is left `None` — it's used
    to bind CWD for the default shell (mirrors `init_run.py`'s `repo_root`
    handling). If you pass your own `run_shell`, `repo_root` is ignored; the
    callable is responsible for its own CWD. `repo_root` defaults to `"."`,
    so the caller (phases/phase-5.md) must invoke this with CWD already at the
    repo root, or pass `repo_root` explicitly."""
    if run_shell is None:
        run_shell = partial(_default_run_shell, cwd=repo_root)

    result = commit_with_retry(message_file, run_shell)
    if result["status"] != "committed":
        return result
    if not push_after:
        return {**result, "pushed": False}

    push_result = push(run_shell)
    if push_result["status"] == "failed":
        return {**result, **push_result}
    return {**result, "pushed": True}


def main(argv: list[str] | None = None) -> int:
    import argparse
    import json

    parser = argparse.ArgumentParser(prog="auto_commit")
    parser.add_argument(
        "-F",
        "--file",
        required=True,
        help="path to a file containing the commit message",
    )
    parser.add_argument(
        "--no-push", action="store_true", help="commit only; skip git push"
    )
    args = parser.parse_args(argv)

    try:
        outcome = auto_commit(args.file, push_after=not args.no_push)
    except Exception as exc:  # noqa: BLE001 — never-crash backstop
        # Anything the fail-soft layers didn't convert (e.g. a
        # UnicodeDecodeError from non-UTF-8 git output) still becomes a JSON
        # report — the consumer is an unattended loop parsing stdout, so a
        # raw traceback is the worst failure mode.
        outcome = {
            "status": "failed",
            "stage": "internal",
            "error": _redact(f"{type(exc).__name__}: {exc}"),
        }
    print(json.dumps(outcome, indent=2))
    return 1 if outcome["status"] == "failed" else 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
