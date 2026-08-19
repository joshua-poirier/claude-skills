"""Working-tree integrity guard for read-only agent dispatch (claude-skills#422).

`estimator`, `reviewer-triage`, the five Phase 2 specialist reviewers, and
`meta-critic` are `tools: Read`, JSON-in/JSON-out agents; `plan-reviser` is
`tools: Read, Edit` scoped to the plan file only. None of them has any
legitimate reason to touch git. #422 recorded two incidents where a
dispatched agent of this shape ignored its declared `tools:` restriction and
committed code / created a worktree anyway despite already having correct
`tools:` frontmatter and `## Security` sections (#408) — a harness-level
enforcement gap this repo cannot close directly. This module's pure diff
logic (independently unit-testable, mirroring gate.py) lets SKILL.md
snapshot git state immediately before and after each dispatch and detect
that class of violation even though it can't prevent it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TypedDict


class GitState(TypedDict):
    head: str
    branch: str
    worktrees: list[str]


def capture_git_state() -> GitState:
    """Snapshot the repo's HEAD commit, checked-out branch, and worktree list.

    Raises subprocess.CalledProcessError / FileNotFoundError / OSError on any
    git failure (empty repo, no git binary, transient index lock). This
    function is intentionally not the fail-open boundary — the CLI's
    `snapshot` branch in `__main__` below is, mirroring resolve_model.py's
    fail-open convention: the pure/library layer stays honest about errors,
    the CLI layer decides how the caller should degrade.
    """

    def _git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, check=True
        ).stdout.strip()

    head = _git("rev-parse", "HEAD")
    branch = _git("branch", "--show-current")
    worktree_lines = _git("worktree", "list", "--porcelain").splitlines()
    worktrees = [
        line.split(" ", 1)[1] for line in worktree_lines if line.startswith("worktree ")
    ]
    return {"head": head, "branch": branch, "worktrees": worktrees}


def diff_git_state(before: GitState, after: GitState) -> dict[str, object]:
    """Compare two capture_git_state() snapshots taken around one dispatch.

    ponytail: catches history/structure mutations only (new commit, a
    branch switch, a new worktree) — a rogue agent that writes or stages
    files without committing is not caught. Upgrade path: also diff `git
    status --porcelain`, excluding the plan file path at the plan-reviser
    dispatch site (its one legitimate write).

    ponytail: this is a repo-wide snapshot with no attribution to the
    dispatched agent — an operator running `git` commands themselves while
    a dispatch is in flight (likely during Phase 2's multi-minute parallel
    wait) trips this exactly like a rogue agent would. Upgrade path: none
    cheap: attribution would need per-process tracking (e.g. a wrapping
    namespace/container), out of scope for this ticket. SKILL.md's
    violation message asks the operator to rule this out first.
    """
    reasons: list[str] = []
    if before["head"] != after["head"]:
        reasons.append(f"HEAD moved: {before['head']} -> {after['head']}")
    if before["branch"] != after["branch"]:
        reasons.append(
            f"checked-out branch changed: {before['branch']!r} -> {after['branch']!r}"
        )
    new_worktrees = sorted(set(after["worktrees"]) - set(before["worktrees"]))
    if new_worktrees:
        reasons.append(f"new git worktree(s) created: {new_worktrees}")
    return {"violated": bool(reasons), "reasons": reasons}


if __name__ == "__main__":
    # `python3 integrity_guard.py snapshot` -> GitState JSON on stdout.
    # `python3 integrity_guard.py diff <before.json> <after.json>` ->
    # {"violated": bool, "reasons": [...]} JSON on stdout. Mirrors
    # resolve_model.py's `__main__` convention so SKILL.md gets one copyable
    # runnable command instead of an inline `python3 -c` heredoc.
    if len(sys.argv) == 2 and sys.argv[1] == "snapshot":
        try:
            print(json.dumps(capture_git_state()))
        except (subprocess.CalledProcessError, FileNotFoundError, OSError) as exc:
            # Fail-open boundary: SKILL.md's guard section treats a non-zero
            # exit here as "warn and proceed ungated for this one dispatch",
            # the same fail-open pattern resolve_model.py/the estimator use
            # elsewhere in this file — a transient git error should not take
            # down the whole run.
            print(f"integrity_guard snapshot failed: {exc}", file=sys.stderr)
            sys.exit(1)
    elif len(sys.argv) == 4 and sys.argv[1] == "diff":
        with open(sys.argv[2], encoding="utf-8") as f:
            before_state = json.load(f)
        with open(sys.argv[3], encoding="utf-8") as f:
            after_state = json.load(f)
        print(json.dumps(diff_git_state(before_state, after_state)))
    else:
        print(
            "usage: integrity_guard.py snapshot | "
            "integrity_guard.py diff <before.json> <after.json>",
            file=sys.stderr,
        )
        sys.exit(1)
