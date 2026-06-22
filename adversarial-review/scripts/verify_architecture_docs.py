from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from _capture_utils import _make_default_reader, _normalize, _truncate

__all__ = ["verify_architecture_docs"]


def verify_architecture_docs(
    architecture_docs: list[dict] | None,
    read_file: Callable[[str], list[str]] | None = None,
    repo_root: str | Path | None = None,
) -> dict:
    """Repair or flag mangled architecture-doc content against the working tree.

    For each {"path", "content"} entry, re-read the on-disk file (authoritative
    source — disk content is always preferred over LLM-transcribed content) and
    compare whole-file. On any line-count or content divergence, overwrite
    "content" with the disk text (repair), set content_integrity: "repaired",
    and record it in the report. Docs that cannot be re-read (absent, unreadable,
    path-traversal) cannot be repaired and are marked content_integrity:
    "suspect". Faithful docs (after trailing-ws / CRLF normalisation) are left
    untouched and produce no report record.

    Unlike verify_diff_capture (a hard FM-17 gate), this is a repair-or-flag
    helper: architecture docs are reference material, so a mangled doc never
    aborts the run. See failure-modes.md FM-18.

    Callers supplying a custom read_file are responsible for their own
    path-traversal enforcement; the default reader (_make_default_reader from
    _capture_utils) raises ValueError on paths escaping the repo root.

    Args:
        architecture_docs: List of {"path", "content"} entries from SKILL Step 6
            (may be None or empty).
        read_file: Optional callable (path) -> list[str] for testing. When None,
            a default reader anchored at repo_root is used.
        repo_root: Root of the repository, used to resolve repo-relative paths.
            When read_file is None and repo_root is None, defaults to Path.cwd()
            exactly as verify_diff_capture does (no ValueError raised); callers
            should always supply it to avoid CWD-sensitivity.

    Returns:
        {"architecture_docs": [...repaired copies...], "report": [...]}.
        Report record keys: path, reason, detail, repaired (bool).
        Reasons: "line-count-mismatch" | "content-mismatch" | "file-absent" |
                 "unreadable" | "invalid-path".
    """
    if read_file is None:
        root = Path(repo_root) if repo_root is not None else Path.cwd()
        reader = _make_default_reader(root)
    else:
        reader = read_file

    out_docs: list[dict] = []
    report: list[dict] = []

    for entry in architecture_docs or []:
        doc = dict(entry)  # shallow copy — never mutate caller input
        out_docs.append(doc)
        path = doc.get("path")

        if not path:
            report.append(
                {
                    "path": path,
                    "reason": "invalid-path",
                    "detail": "entry is missing 'path'",
                    "repaired": False,
                }
            )
            doc["content_integrity"] = "suspect"
            continue

        _p = Path(path)
        # Reject absolute paths, `..` traversal, and backslashes. On POSIX a
        # backslash is a valid filename byte, so Path() treats "docs\\..\\x" as a
        # single segment and the `..` check would not fire — guard it explicitly
        # so a custom (test-double) reader that splits on backslash cannot be
        # tricked into escaping the repo root.
        if _p.is_absolute() or ".." in _p.parts or "\\" in path:
            report.append(
                {
                    "path": path,
                    "reason": "invalid-path",
                    "detail": "path is absolute or contains '..' / backslash traversal",
                    "repaired": False,
                }
            )
            doc["content_integrity"] = "suspect"
            continue

        try:
            disk_lines = reader(path)
        except FileNotFoundError:
            report.append(
                {
                    "path": path,
                    "reason": "file-absent",
                    "detail": "architecture doc not found in working tree",
                    "repaired": False,
                }
            )
            doc["content_integrity"] = "suspect"
            continue
        except (OSError, UnicodeDecodeError):
            report.append(
                {
                    "path": path,
                    "reason": "unreadable",
                    "detail": "architecture doc could not be read as text",
                    "repaired": False,
                }
            )
            doc["content_integrity"] = "suspect"
            continue
        except ValueError:
            report.append(
                {
                    "path": path,
                    "reason": "invalid-path",
                    "detail": "path resolved outside the repository root",
                    "repaired": False,
                }
            )
            doc["content_integrity"] = "suspect"
            continue

        content_lines = (doc.get("content") or "").splitlines()

        reason = None
        detail = None
        if len(content_lines) != len(disk_lines):
            reason = "line-count-mismatch"
            detail = (
                f"assembled {len(content_lines)} line(s) but disk file has "
                f"{len(disk_lines)} line(s)"
            )
        else:
            mismatch = next(
                (
                    i
                    for i, (c, d) in enumerate(
                        zip(content_lines, disk_lines, strict=False)
                    )
                    if _normalize(c) != _normalize(d)
                ),
                None,
            )
            if mismatch is not None:
                reason = "content-mismatch"
                got = _truncate(content_lines[mismatch])
                want = _truncate(disk_lines[mismatch])
                detail = f"line {mismatch + 1}: assembled {got} vs disk {want}"

        if reason is not None:
            doc["content"] = "\n".join(disk_lines)
            doc["content_integrity"] = "repaired"
            report.append(
                {
                    "path": path,
                    "reason": reason,
                    "detail": detail,
                    "repaired": True,
                }
            )

    return {"architecture_docs": out_docs, "report": report}
