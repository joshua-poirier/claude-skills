"""Find callers of a removed public Python symbol left in files the diff
never touches (issue #390) — a class of miss reviewers currently cannot see.

This consumes RAW `git diff <base_ref>` text (NOT `diff_payload`), for the
same reason `check_lifecycle_protection_removal.py` does: `parse_diff()`
retains only new-side (`+`/context) lines for a *modified* file, so a removed
`def public_thing():` in an otherwise-edited file is not present in
`diff_payload` at all. Only a whole-file deletion (`+++ /dev/null`) produces a
`side: "old"` entry with old-side content — this script handles both cases by
parsing the raw diff text directly for both, one code path.

ponytail: Python-only, and only module-level (unindented) `def`/`class` lines
— regex-matched, not AST-parsed, matching every other diff scanner in this
directory (see `check_lifecycle_protection_removal.py`). Misses class methods,
decorated/nested defs, and non-Python languages. Extend to other languages, or
switch to `ast`-based detection scoped to each hunk's old-side reconstruction,
if this heuristic proves too coarse in practice.

Enrichment only: fails open to [] on any error — never raises.
"""

from __future__ import annotations

import logging
import re
import subprocess  # nosec B404

_log = logging.getLogger(__name__)

_DEF_RE = re.compile(r"^-(?:async\s+def|def|class)\s+([A-Za-z_]\w*)")
_ADDED_DEF_RE = re.compile(r"^\+(?:async\s+def|def|class)\s+([A-Za-z_]\w*)")
_MAX_CALLERS = 10
_MAX_SYMBOLS = 20


def find_removed_symbol_callers(
    diff_text: str, repo_root: str, changed_paths: set[str] | None = None
) -> list[dict]:
    """Return remaining callers for each removed public Python symbol.

    One entry per removed symbol that still has at least one caller outside
    the files this diff already touches: {"symbol", "removed_from",
    "callers": [{"file", "line", "text"}, ...], "truncated"}. Symbols with no
    remaining external callers are omitted entirely — not review-worthy.
    Returns [] on empty/non-string input or any error (never raises).

    `changed_paths`, when provided, is used as the exclusion set of files
    already touched by this diff instead of re-deriving it from raw
    diff-header text via `_changed_files()`. Callers that already have a
    canonically parsed file list (e.g. `context-builder`'s `diff_payload`,
    produced by `normalize_diff.parse_diff()`) should pass it here rather
    than rely on this module's own bespoke header parser. Falls back to
    `_changed_files(diff_text)` when omitted.

    Checks at most `_MAX_SYMBOLS` removed symbols (in diff order) — each
    symbol costs one `git grep` subprocess call, so this bounds worst-case
    wall-clock for diffs that remove many top-level symbols.
    """
    if not isinstance(diff_text, str) or not diff_text:
        return []

    try:
        removed = _find_removed_symbols(diff_text)
        if not removed:
            return []
        # ponytail: hard cap bounds worst case to _MAX_SYMBOLS grep calls;
        # batch/parallelize the grep calls if this proves too tight in practice.
        removed = removed[:_MAX_SYMBOLS]

        changed_files = (
            changed_paths if changed_paths is not None else _changed_files(diff_text)
        )
        results: list[dict] = []
        for symbol, removed_from in removed:
            exclude = changed_files | {removed_from}
            callers = _find_callers(symbol, repo_root, exclude)
            if callers:
                results.append(
                    {
                        "symbol": symbol,
                        "removed_from": removed_from,
                        "callers": callers[:_MAX_CALLERS],
                        "truncated": len(callers) > _MAX_CALLERS,
                    }
                )
        return results
    except Exception as e:
        _log.warning("find_removed_symbol_callers: error: %s", e)
        return []


def _find_removed_symbols(diff_text: str) -> list[tuple[str, str]]:
    """Parse (symbol_name, file_path) for removed top-level def/class lines in
    .py files.

    A symbol whose `-def`/`-class` line is matched by a `+def`/`+class` line
    for the same name in the same file is a signature/decorator edit, not a
    removal, and is excluded — otherwise every `def foo(a):` → `def foo(a, b):`
    change would flood reviewers with false "removed symbol" findings.
    """
    removed: list[tuple[str, str]] = []
    readded: set[tuple[str, str]] = set()
    old_path: str | None = None
    current_path: str | None = None
    is_python = False

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            old_path = None
            current_path = None
            is_python = False
        elif line.startswith("--- "):
            raw = line[4:]
            old_path = raw[2:] if raw.startswith("a/") else raw
        elif line.startswith("+++ "):
            raw = line[4:]
            new_path = raw[2:] if raw.startswith("b/") else raw
            if new_path == "/dev/null" and old_path and old_path != "/dev/null":
                current_path = old_path  # pure deletion: report under the old path
            else:
                current_path = new_path
            is_python = bool(current_path) and current_path.endswith(".py")
        elif is_python and current_path and line.startswith("-"):
            m = _DEF_RE.match(line)
            if m:
                name = m.group(1)
                if not name.startswith("_"):
                    removed.append((name, current_path))
        elif is_python and current_path and line.startswith("+"):
            m = _ADDED_DEF_RE.match(line)
            if m:
                readded.add((m.group(1), current_path))

    return [entry for entry in removed if entry not in readded]


def _changed_files(diff_text: str) -> set[str]:
    """Return every old-side and new-side path touched by this diff."""
    paths: set[str] = set()
    for line in diff_text.splitlines():
        if line.startswith("--- ") or line.startswith("+++ "):
            raw = line[4:]
            path = raw[2:] if raw.startswith(("a/", "b/")) else raw
            if path != "/dev/null":
                paths.add(path)
    return paths


def _find_callers(symbol: str, repo_root: str, exclude: set[str]) -> list[dict]:
    """git grep for word-boundary usages of `symbol` in *.py files, excluding
    `exclude` paths.

    Matching is literal word-boundary text search, not scope/import-aware —
    a same-named method or variable elsewhere in the repo (e.g. `close`,
    `run`) can match without being a real caller of the removed symbol.
    Consumers of this result must treat entries as candidates to verify, not
    confirmed callers (see `context-builder/SKILL.md` Step 9l's Limitations
    paragraph and `reviewer-generalist.md`'s Removed Symbol Caller Reporting
    section).
    """
    try:
        result = subprocess.run(  # nosec B603 B607
            ["git", "grep", "-n", "-w", "-e", symbol, "--", "*.py"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return []

    if result.returncode not in (0, 1):  # 1 == git grep found no matches, not an error
        return []

    callers: list[dict] = []
    for line in result.stdout.splitlines():
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        path, line_no, text = parts
        if path in exclude or not line_no.isdigit():
            continue
        callers.append({"file": path, "line": int(line_no), "text": text.strip()})
    return callers
