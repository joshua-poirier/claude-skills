from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

# Shared capture/normalisation helpers used by both verify_diff_capture.py
# (FM-17 diff-capture gate) and verify_architecture_docs.py (FM-18 architecture-
# doc fidelity guard). These were originally private to verify_diff_capture; they
# are intentionally public here so cross-module imports do not couple to private
# symbols whose names could change in a refactor.


def _truncate(s: str, n: int = 40) -> str:
    """Truncate a string for safe embedding in diagnostic messages."""
    return repr(s[:n]) + ("..." if len(s) > n else "")


def _normalize(line: str) -> str:
    """Strip trailing whitespace and normalize CR/LF line endings only.

    Preserves leading indentation so that structurally-significant indentation
    differences (Python/YAML/Go/Make) are detected as divergences. Only strips
    the trailing end to avoid false positives on CRLF vs LF rendering.
    """
    return line.rstrip()


def _make_default_reader(
    repo_root: str | Path, symlink_as_target: bool = False
) -> Callable[[str], list[str]]:
    """Return a reader that resolves repo-relative paths against repo_root.

    This avoids CWD-sensitivity: open(path) would silently open the wrong file
    (or raise FileNotFoundError) when the process CWD is not the repo root
    (e.g. in a worktree or subdirectory).
    """
    root = Path(repo_root)

    def _read(path: str) -> list[str]:
        """Read a working-tree file into a list of lines (newline-stripped).

        With symlink_as_target, a symlink reads as its target text (git's blob
        for the link) instead of being followed.
        Raises FileNotFoundError when the file is absent and OSError when it
        cannot be read; callers turn those into skip-or-divergence records
        rather than letting them propagate.
        """
        candidate = root / path
        if not candidate.parent.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"path {path!r} resolves outside repo root")
        if symlink_as_target and candidate.is_symlink():
            return [os.readlink(candidate)]
        if not candidate.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"path {path!r} resolves outside repo root")
        with open(candidate, encoding="utf-8", errors="replace", newline="") as fh:
            lines = fh.read().split("\n")
        if lines[-1] == "":
            lines.pop()
        return lines

    return _read
