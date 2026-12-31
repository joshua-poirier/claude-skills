"""Detect files concurrently modified by both branches when this branch is
behind its base ref (issue #256).

`context-builder` diffs the working tree against the merge-base of `base_ref` and HEAD. When this branch is
behind `base_ref` (i.e. `base_ref` has commits not in this branch's history)
AND `base_ref` has changed a path this branch also changes since they
diverged, merging can silently revert `base_ref`'s concurrent change with no
textual conflict — the two branches' edits do not have to overlap
line-for-line to produce this risk, so CI stays green and no reviewer is ever
shown the base branch's side of the change.

Detection is path-level only for v1: a file changed by both branches since
the merge-base is flagged even if the changed regions do not overlap. This is
a deliberate scope decision (see ticket #256) — path-level overlap on a
behind-base branch is already a reproducible, actionable signal.
"""

from __future__ import annotations

import subprocess  # nosec B404
from collections.abc import Callable


def _default_runner(cmd: list[str]) -> str:
    result = subprocess.run(cmd, capture_output=True, text=True)  # nosec B603 B607
    if result.returncode != 0:
        raise RuntimeError(
            f"Command {cmd} failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    return result.stdout.rstrip("\n")


def check_stale_base_overlap(
    diff_payload: dict,
    base_ref: str,
    run_shell: Callable[[list[str]], str] | None = None,
) -> list[dict]:
    """Return findings for paths the base branch and this PR both changed
    since they diverged, while this branch is behind base_ref.

    Args:
        diff_payload: The parsed diff payload from normalize_diff.parse_diff(),
            used only to anchor findings to a real hunk range (never re-parsed
            or re-diffed).
        base_ref: The git ref to compare against (e.g. 'origin/main').
        run_shell: Optional callable (list[str]) -> str for testing. Defaults
            to subprocess.

    Returns:
        List of finding dicts (empty when the branch is not behind base_ref,
        no overlapping path is found, or no overlapping path has a resolvable
        anchor in diff_payload).

    Raises:
        ValueError: if `run_shell` returns empty or multi-line output for the
            `git merge-base` call, so a malformed ref never silently
            masquerades as "not behind". A real `git merge-base HEAD <ref>`
            invocation (no `--all`) always returns at most one SHA; this
            guards against a misbehaving or unrelated-histories `run_shell`
            rather than a scenario plain `git merge-base` can itself produce.
    """
    if run_shell is None:
        run_shell = _default_runner

    merge_base = run_shell(["git", "merge-base", "HEAD", base_ref])
    if not merge_base.strip() or "\n" in merge_base.strip():
        raise ValueError(
            f"git merge-base returned malformed output (expected exactly one "
            f"SHA, got {merge_base!r})"
        )
    base_tip = run_shell(["git", "rev-parse", base_ref])

    if merge_base == base_tip:
        return []  # base_ref is an ancestor of HEAD — this branch is not behind.

    base_raw = run_shell(["git", "diff", "--name-only", merge_base, base_tip])
    base_changed = {p for p in base_raw.splitlines() if p.strip()}

    pr_raw = run_shell(["git", "diff", "--name-only", merge_base, "HEAD"])
    pr_changed = {p for p in pr_raw.splitlines() if p.strip()}

    overlap = sorted(base_changed & pr_changed)
    if not overlap:
        return []

    anchors = _anchor_by_path(diff_payload)

    findings: list[dict] = []
    for path in overlap:
        anchor = anchors.get(path)
        if anchor is None:
            continue  # No new-side hunk to anchor to (e.g. deleted by this PR).
        findings.append(_make_finding(path, base_ref, anchor))
    return findings


def _anchor_by_path(diff_payload: dict) -> dict[str, tuple[int, int]]:
    """Map each new-side file path to its first hunk's (start_line, end_line)."""
    anchors: dict[str, tuple[int, int]] = {}
    for file in diff_payload.get("files", []):
        if file.get("side") != "new":
            continue
        path = file.get("path")
        if not path or path in anchors:
            continue
        hunks = file.get("hunks") or []
        if not hunks:
            continue
        first = hunks[0]
        start = first.get("start_line")
        if start is None:
            continue
        end = first.get("end_line", start)
        anchors[path] = (start, end if end is not None else start)
    return anchors


def _make_finding(path: str, base_ref: str, anchor: tuple[int, int]) -> dict:
    start, end = anchor
    return {
        "file": path,
        "side": "new",
        "start_line": start,
        "end_line": end,
        "severity": "medium",
        "title": (
            f"Branch is behind `{base_ref}`; `{path}` was changed on both "
            f"the base and this PR"
        ),
        "explanation": (
            f"This branch is behind `{base_ref}`. `{base_ref}` has changed "
            f"`{path}` since this branch diverged from it, and this PR also "
            f"modifies `{path}`. The two branches' edits do not have to "
            f"overlap line-for-line to produce this risk, so merging may "
            f"silently revert `{base_ref}`'s concurrent change with no "
            f"textual conflict."
        ),
        "suggestion": (
            f"Rebase onto current `{base_ref}` and reconcile `{path}` before merge."
        ),
    }
