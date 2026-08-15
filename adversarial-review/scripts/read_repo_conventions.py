"""Feed the target repo's own CLAUDE.md in as convention ground truth (issue #390),
instead of reviewers inferring conventions from the diff alone.

Enrichment only: missing file, non-file path, or any read error fails open to
None — never raises.
"""

from __future__ import annotations

from pathlib import Path

_MAX_CHARS = 20_000


def read_repo_conventions(repo_root: str) -> dict | None:
    """Return the repo-root CLAUDE.md as {"path", "content", "truncated"}, or None.

    Only the repo-root CLAUDE.md is read (not nested CLAUDE.md files or
    parent-directory ancestors) — matches the ticket's ask for "the target
    repo's own CLAUDE.md". Content is capped at _MAX_CHARS characters to keep
    the review context payload bounded; `truncated` is True when the cap was
    hit.
    """
    path = Path(repo_root) / "CLAUDE.md"
    try:
        if not path.is_file():
            return None
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    truncated = len(text) > _MAX_CHARS
    if truncated:
        text = text[:_MAX_CHARS]
    return {"path": "CLAUDE.md", "content": text, "truncated": truncated}
