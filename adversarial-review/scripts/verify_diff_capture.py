from __future__ import annotations

from collections.abc import Callable
from pathlib import Path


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
        OSError when it cannot be read as text; verify_diff_capture turns those
        into skip-or-divergence records rather than letting them propagate.
        """
        resolved = (root / path).resolve()
        if not resolved.is_relative_to(root.resolve()):
            raise ValueError(f"path {path!r} resolves outside repo root")
        with open(resolved, encoding="utf-8") as fh:
            return fh.read().splitlines()

    return _read


def verify_diff_capture(
    diff_payload: dict,
    read_file: Callable[[str], list[str]] | None = None,
    repo_root: str | Path | None = None,
) -> list[dict]:
    """Confirm each new-side hunk's content matches the working-tree file.

    For every FileEntry with side == "new" and at least one content-bearing
    hunk, read the working-tree file and verify that, for each hunk,
    content[i] matches working-tree line (start_line + i) after stripping
    trailing whitespace (leading indentation is preserved so structural
    phantom differences are not masked). A faithful diff capture yields an
    empty list; any divergence means reviewers would be handed phantom content
    (issue #214, FM-17).

    side == "old" entries (deletions) are skipped — the file is absent from the
    working tree by design and is already gated by check_deletion_integrity.
    Files whose only hunks have empty content (e.g. binary adds) are skipped
    without being read. OSError / UnicodeDecodeError (unreadable / binary) are
    treated as unverifiable skips rather than divergences, to avoid conflating
    environment errors with phantom-diff detection.

    For genuine new-file adds (new_file == True) captured as a single
    line-1 hunk, the content must cover the entire working-tree file — a diff
    shorter than the actual file (the #214 truncation shape) is flagged as
    "line-count-mismatch". This check is gated on new_file: a modified file
    whose single top-of-file hunk omits later lines is a faithful partial
    capture (git only emits the hunk window) and is intentionally NOT flagged.

    Args:
        diff_payload: The parsed payload from parse_diff().
        read_file: Optional callable (path) -> list[str] for testing.
            When None, a default reader anchored at repo_root is used.
        repo_root: Root of the repository, used to resolve repo-relative paths.
            Required when read_file is None. Defaults to Path.cwd() if absent;
            callers should always supply it to avoid CWD-sensitivity.

    Returns:
        A list of divergence dicts (empty when the capture is faithful). Each
        dict has keys: path, reason, detail. At most one record per file — the
        first divergence is enough to flag it.
        Reasons: "file-absent" | "line-count-short" | "line-count-mismatch" |
                 "content-mismatch" | "invalid-path" | "invalid-start-line"
    """
    if read_file is None:
        root = Path(repo_root) if repo_root is not None else Path.cwd()
        reader = _make_default_reader(root)
    else:
        reader = read_file
    divergences: list[dict] = []

    for file in diff_payload.get("files", []):
        if file.get("side") != "new":
            continue
        path = file.get("path")
        if not path:
            continue

        # Guard against path traversal before any file I/O.
        _p = Path(path)
        if _p.is_absolute() or ".." in _p.parts:
            divergences.append(
                {
                    "path": path,
                    "reason": "invalid-path",
                    "detail": "path is absolute or contains '..' traversal components",
                }
            )
            continue

        verifiable = [h for h in file.get("hunks", []) if h.get("content")]
        if not verifiable:
            # Binary add or no-content entry — nothing to compare. Do not read.
            continue

        try:
            file_lines = reader(path)
        except FileNotFoundError:
            divergences.append(
                {
                    "path": path,
                    "reason": "file-absent",
                    "detail": (
                        "diff records this file as present (side=new) but it is "
                        "absent from the working tree"
                    ),
                }
            )
            continue
        except (OSError, UnicodeDecodeError):
            # Unreadable or binary file: cannot confirm or deny a phantom.
            # Treat as unverifiable skip rather than a divergence to avoid
            # conflating environment errors with phantom-diff detection.
            continue
        except ValueError:
            # Defence-in-depth: _make_default_reader raises ValueError when the
            # resolved path escapes the repo root (unreachable when the
            # pre-validation above caught the traversal first).
            divergences.append(
                {
                    "path": path,
                    "reason": "invalid-path",
                    "detail": "path resolved outside the repository root",
                }
            )
            continue

        flagged = False
        for hunk in verifiable:
            content = hunk["content"]
            start = hunk.get("start_line")  # 1-indexed, inclusive; None if missing
            if start is None:
                divergences.append(
                    {
                        "path": path,
                        "reason": "invalid-start-line",
                        "detail": "hunk is missing start_line",
                    }
                )
                flagged = True
                break
            if start < 1:
                divergences.append(
                    {
                        "path": path,
                        "reason": "invalid-start-line",
                        "detail": f"hunk start_line={start} is < 1",
                    }
                )
                flagged = True
                break
            begin = start - 1  # 0-indexed slice start
            end = begin + len(content)

            if end > len(file_lines):
                divergences.append(
                    {
                        "path": path,
                        "reason": "line-count-short",
                        "detail": (
                            f"hunk claims lines {start}..{start + len(content) - 1} "
                            f"but the working-tree file has only "
                            f"{len(file_lines)} line(s)"
                        ),
                    }
                )
                flagged = True
                break

            actual = file_lines[begin:end]
            mismatch = next(
                (
                    i
                    for i, (c, a) in enumerate(zip(content, actual, strict=False))
                    if _normalize(c) != _normalize(a)
                ),
                None,
            )
            if mismatch is not None:
                lineno = start + mismatch
                divergences.append(
                    {
                        "path": path,
                        "reason": "content-mismatch",
                        "detail": (
                            f"line {lineno}: diff content does not match the working "
                            f"tree (diff={_truncate(content[mismatch])} vs "
                            f"tree={_truncate(actual[mismatch])})"
                        ),
                    }
                )
                flagged = True
                break

        if flagged:
            continue

        # Mirror-truncation check: only for a genuine new-file add
        # (new_file == True) captured as a single line-1 hunk, where the content
        # must cover the entire working-tree file. A diff that faithfully
        # captures lines 1..N but the file has M > N lines is the #214 shape.
        # Gating on new_file is essential: a *modified* file also produces a
        # single line-1 hunk that captures only the hunk window (git emits just
        # the changed region + context), so without this gate every top-of-file
        # edit in a longer file would be a false positive (#214 regression).
        if (
            file.get("new_file")
            and len(verifiable) == 1
            and verifiable[0].get("start_line") == 1
            and len(verifiable[0].get("content", [])) < len(file_lines)
        ):
            captured = len(verifiable[0]["content"])
            total = len(file_lines)
            divergences.append(
                {
                    "path": path,
                    "reason": "line-count-mismatch",
                    "detail": (
                        f"diff captures only {captured} line(s) but the working-tree "
                        f"file has {total} line(s) — likely a truncated capture "
                        f"(the #214 shape)"
                    ),
                }
            )

    return divergences
