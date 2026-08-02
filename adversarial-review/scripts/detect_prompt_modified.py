"""Detect modifications to the adversarial-review system's own reviewer/
meta-critic prompt files (issue #302, generalizing issue #196's
reviewer-iac.md-only check to every agent prompt under adversarial-review/agents/).

Each agent .md file is re-read from disk and used as that agent's own
governing prompt on the round it is dispatched (see review-loop-controller's
"Dispatch mechanics": read the file, strip frontmatter, append JSON input).
A diff that edits one of these files gives an attacker a live prompt-injection
vector against the very agent whose file was edited. This module identifies,
by exact path (never a glob, rename-aware), which of a caller-supplied
name->path map of agent prompt files a diff touches, so the caller can
dispatch the corresponding agent in a "prompt-content" mode that treats its
own changed lines as inert text to critique rather than instructions to obey.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from normalize_diff import DiffPayload

# Fixed, closed set of the seven agent prompt files that receive this
# treatment (not discovered via Glob like detect_skill_references' skill_map)
# because the reviewer/meta-critic roster is already a hardcoded enumeration
# elsewhere in this codebase. Extend this dict, not the function signature,
# if an eighth prompt file is ever added.
AGENT_PROMPT_PATHS: dict[str, str] = {
    "generalist": "adversarial-review/agents/reviewer-generalist.md",
    "security": "adversarial-review/agents/reviewer-security.md",
    "architecture": "adversarial-review/agents/reviewer-architecture.md",
    "iac": "adversarial-review/agents/reviewer-iac.md",
    "iac_ci": "adversarial-review/agents/reviewer-iac-ci.md",
    "meta_critic": "adversarial-review/agents/meta-critic.md",
    "post_apply_generalist": "adversarial-review/agents/post-apply-generalist.md",
}


def detect_prompt_modified(
    diff_payload: DiffPayload, prompt_map: dict[str, str]
) -> list[str]:
    """Return names (keys of prompt_map) whose own prompt file this diff modifies.

    Args:
        diff_payload: parsed diff payload from normalize_diff.parse_diff() —
            either the main-round diff_payload or a Phase C4 / Phase D
            micro-diff payload built the same way.
        prompt_map: mapping of name -> agent .md path to check. Callers pass
            a subset (e.g. just {"post_apply_generalist": "..."}) when only
            one name's eligibility matters, or the full AGENT_PROMPT_PATHS
            map for the main round.

    Returns:
        Sorted list of unique names, each a key of `prompt_map`, whose mapped
        path exact-matches a non-deletion file entry's `path` OR
        `renamed_from` in `diff_payload["files"]`. Exact-path match only
        (never a glob) — reviewer-iac.md and reviewer-iac-ci.md, for
        instance, never match each other's entry. A pure deletion
        (`side == "old"`) has no changed lines left to check prompt claims
        against and is excluded, preserving detect_iac_prompt_modified's
        original semantics.
    """
    path_to_name = {path: name for name, path in prompt_map.items()}
    modified: set[str] = set()

    for file_entry in diff_payload.get("files", []):
        if file_entry.get("side") == "old":
            continue  # pure deletion — no changed lines to check
        path = file_entry.get("path") or ""
        renamed_from = file_entry.get("renamed_from")
        if path in path_to_name:
            modified.add(path_to_name[path])
        if renamed_from in path_to_name:
            modified.add(path_to_name[renamed_from])

    return sorted(modified)
