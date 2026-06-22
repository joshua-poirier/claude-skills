from __future__ import annotations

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


def _make_default_reader(repo_root: str | Path) -> Callable[[str], list[str]]:
    """Return a reader that resolves repo-relative paths against repo_root.

    This avoids CWD-sensitivity: open(path) would silently open the wrong file
    (or raise FileNotFoundError) when the process CWD is not the repo root
    (e.g. in a worktree or subdirectory).
    """
    root = Path(repo_root)

    def _read(path: str) -> list[str]:
        """Read a working-tree file into a list of lines (newline-stripped).

        Raises FileNotFoundError when the file is absent and UnicodeDecodeError /
        OSError when it cannot be read as text; callers turn those into
        skip-or-divergence records rather than letting them propagate.
        """
        resolved = (root / path).resolve()
        if not resolved.is_relative_to(root.resolve()):
            raise ValueError(f"path {path!r} resolves outside repo root")
        with open(resolved, encoding="utf-8") as fh:
            return fh.read().splitlines()

    return _read
