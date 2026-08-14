import os
import re
import subprocess  # nosec B404
from collections.abc import Callable
from typing import Any

_SHELL_TIMEOUT_SECONDS = 30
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
            f"Command {cmd} timed out after {_SHELL_TIMEOUT_SECONDS}s"
        ) from exc
    if result.returncode != 0:
        raise RuntimeError(
            f"Command {cmd} failed (exit {result.returncode}): "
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
    staged_output = run_shell(["git", "diff", "--cached", "--name-only"]).strip()
    if not staged_output:
        return {"status": "noop", "reason": "nothing staged to commit"}
    staged_files = staged_output.splitlines()

    try:
        run_shell(["git", "commit", "-F", message_file])
        retried = False
    except RuntimeError:
        # A failed `git commit` never touches the index, so the index still
        # holds exactly the files originally staged for this commit — safe
        # to re-stage those same paths (now containing the hook's in-place
        # fixes) without sweeping in unrelated working-tree changes.
        run_shell(["git", "add", "--", *staged_files])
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

    sha = run_shell(["git", "rev-parse", "HEAD"]).strip()
    return {"status": "committed", "sha": sha, "retried": retried}
