from __future__ import annotations

import subprocess  # nosec B404
from collections.abc import Callable


def _default_runner(cmd: list[str]) -> str:
    result = subprocess.run(cmd, capture_output=True, text=True)  # nosec B603 B607
    if result.returncode != 0:
        raise RuntimeError(
            f"Command {cmd} failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    return result.stdout.rstrip("\n")


def check_deletion_integrity(
    base_ref: str,
    run_shell: Callable[[list[str]], str] | None = None,
) -> list[str]:
    """Return paths that the diff marks as deleted but are still in the index.

    Args:
        base_ref: The git ref or commit to diff against (build_context passes
            the merge-base SHA).
        run_shell: Optional callable (list[str]) -> str for testing.
            Defaults to subprocess.

    Returns:
        List of merge-reintroduced paths (empty on a clean branch).
    """
    if run_shell is None:
        run_shell = _default_runner

    raw = run_shell(["git", "diff", "-z", base_ref, "--diff-filter=D", "--name-only"])
    deleted_paths = [p for p in raw.split("\0") if p.strip()]

    offenders: list[str] = []
    for path in deleted_paths:
        in_index = run_shell(["git", "ls-files", "-z", "--", path])
        if in_index:
            offenders.append(path)

    return offenders
