"""Feed the target repo's own convention docs (default CLAUDE.md) in as
convention ground truth (issue #390), instead of reviewers inferring
conventions from the diff alone.

Enrichment only: missing file, non-file path, or any read error fails open to
None — never raises.
"""

from __future__ import annotations

import re
from pathlib import Path

_MAX_CHARS = 20_000
# Doc paths come from a PR-editable config and are echoed to the reviewers as
# `repo_conventions.path`, so only plain path characters are accepted.
_SAFE_DOC = re.compile(r"[A-Za-z0-9._/-]{1,200}")
_ENVELOPE_TAG = re.compile(
    r"<[\s/]*untrusted_repo_conventions(?:[^>]*>)?", re.IGNORECASE
)


def _strip_envelope(text: str) -> str:
    """Remove envelope tags (whitespace/attribute/case variants and unterminated
    fragments too) until stable, so a nested form cannot reassemble into a live
    tag after one pass."""
    while (stripped := _ENVELOPE_TAG.sub("", text)) != text:
        text = stripped
    return text


_DOC_SUFFIXES = {".md", ".markdown", ".txt", ".rst"}


def read_repo_conventions(repo_root: str, docs: list[str] | None = None) -> dict | None:
    """Return the listed docs as {"path": [...], "content", "truncated"}, or None.

    `docs` defaults to ["CLAUDE.md"]. Each doc that exists as a regular file
    inside `repo_root` is read and joined under a `## <path>` header. Paths
    come from .adversarial-review.yaml, which the diff under review can edit,
    so absolute paths and anything resolving (symlinks included) outside
    `repo_root` are skipped, as are paths with a `.git` component (any case),
    non-doc suffixes (see _DOC_SUFFIXES), and names outside _SAFE_DOC. Content
    has the envelope tags the controller wraps it in stripped. The whole
    concatenation is capped at _MAX_CHARS; each file is read at most
    _MAX_CHARS + 1 chars, and docs after the cap is exhausted are neither read
    nor listed. `truncated` is True when the cap was hit or a doc was dropped
    by it.
    """
    root = Path(repo_root).resolve()
    paths: list[str] = []
    parts: list[str] = []
    total = 0
    truncated = False
    for doc in ["CLAUDE.md"] if docs is None else docs:
        if total >= _MAX_CHARS:
            truncated = True
            break
        if not _SAFE_DOC.fullmatch(doc):
            continue
        try:
            real = (root / doc).resolve()
            if (
                not real.is_relative_to(root)
                or ".git" in (p.lower() for p in real.relative_to(root).parts)
                or real.suffix.lower() not in _DOC_SUFFIXES
                or not real.is_file()
            ):
                continue
            with real.open(encoding="utf-8", errors="replace") as f:
                text = f.read(_MAX_CHARS + 1)
        # RuntimeError: Path.resolve() on a symlink loop, before Python 3.13.
        except (OSError, ValueError, RuntimeError):
            continue
        paths.append(doc)
        parts.append(f"## {doc}\n{_strip_envelope(text)}")
        total += len(parts[-1]) + 2  # + the "\n\n" separator
    if not paths:
        return None
    content = "\n\n".join(parts)
    return {
        "path": paths,
        "content": content[:_MAX_CHARS],
        "truncated": truncated or len(content) > _MAX_CHARS,
    }
