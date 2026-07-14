"""Detect skill-name references inside changed SKILL.md files (issue #157).

When a diff modifies a SKILL.md that names another skill by its directory
name (e.g. "the `implement-review` skill commits before advancing the
baseline"), the referenced skill's own file is not part of the diff, so no
reviewer can verify the claim against how that skill actually behaves. This
module finds which other skills a changed SKILL.md mentions, by
backtick-quoted directory name, so context-builder can fetch and attach
their content as read-only reference context for the generalist reviewer.
"""

from __future__ import annotations

import re

_BACKTICK_TOKEN = re.compile(r"`([a-z][a-z0-9-]*)`")


def detect_skill_references(diff_payload: dict, skill_map: dict[str, str]) -> list[str]:
    """Return skill names referenced by changed SKILL.md files.

    Args:
        diff_payload: parsed diff payload from normalize_diff.parse_diff().
        skill_map: mapping of skill directory name -> its SKILL.md path,
            covering every skill discovered in the repository (not just
            those touched by this diff).

    Returns:
        Sorted list of unique names, each a key of `skill_map`, that are
        backtick-quoted somewhere in the new-side hunk content of a changed
        file whose path is itself a value in `skill_map`. A file's mention
        of its own skill name is excluded.
    """
    path_to_name = {path: name for name, path in skill_map.items()}
    referenced: set[str] = set()

    for file in diff_payload.get("files", []):
        if file.get("side") != "new":
            continue
        own_name = path_to_name.get(file.get("path") or "")
        if own_name is None:
            continue  # not a known skill's SKILL.md
        for hunk in file.get("hunks", []):
            for line in hunk.get("content", []):
                for token in _BACKTICK_TOKEN.findall(line):
                    if token in skill_map and token != own_name:
                        referenced.add(token)

    return sorted(referenced)
