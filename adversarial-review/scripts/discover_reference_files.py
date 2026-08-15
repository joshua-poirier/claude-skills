"""Surface unchanged same-directory sibling files as established-pattern
references for newly added files in the diff (issue #390), so reviewers can
check a new file against local convention instead of guessing from the diff
alone.

Enrichment only: any error fails open to [] — never raises.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from normalize_diff import DiffPayload

_log = logging.getLogger(__name__)

_MAX_SIBLINGS = 5


def discover_reference_files(diff_payload: DiffPayload, repo_root: str) -> list[dict]:
    """Return sibling-file suggestions for each newly added file in the diff.

    For every `side: "new"` file entry flagged `new_file: True`, lists up to
    `_MAX_SIBLINGS` other files already present in the same directory
    (alphabetical), excluding files also present in this diff and dotfiles.
    Directories with no qualifying siblings are omitted entirely — not
    review-worthy. Returns [] on any error (never raises).

    `path` values come from the diff under review and are therefore untrusted:
    an absolute path or one containing `..`/backslash traversal is rejected
    outright, and the resolved sibling directory is additionally verified to
    stay within `repo_root` before it is ever listed — mirrors the path-safety
    check in `verify_architecture_docs.py`.
    """
    try:
        changed_paths = {
            f["path"] for f in diff_payload.get("files", []) if f.get("path")
        }
        repo_path = Path(repo_root)
        resolved_repo = repo_path.resolve()
        results: list[dict] = []

        for file_entry in diff_payload.get("files", []):
            if file_entry.get("side") != "new" or not file_entry.get("new_file"):
                continue
            new_path = file_entry.get("path")
            if not new_path:
                continue

            _p = Path(new_path)
            if _p.is_absolute() or ".." in _p.parts or "\\" in new_path:
                continue

            rel_dir = _p.parent
            directory = repo_path / rel_dir
            if not directory.is_dir():
                continue
            if not directory.resolve().is_relative_to(resolved_repo):
                continue

            siblings = sorted(
                p.name
                for p in directory.iterdir()
                if p.is_file()
                and not p.name.startswith(".")
                and str(rel_dir / p.name) not in changed_paths
            )
            if not siblings:
                continue

            results.append(
                {
                    "new_file": new_path,
                    "siblings": siblings[:_MAX_SIBLINGS],
                    "truncated": len(siblings) > _MAX_SIBLINGS,
                }
            )
        return results
    except Exception as e:  # malformed payload entries included — never raise
        _log.warning("discover_reference_files: error: %s", e)
        return []
