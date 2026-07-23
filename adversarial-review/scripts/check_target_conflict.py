"""Detect merge conflicts between this branch and the CURRENT tip of the
target branch, independent of the (possibly pinned) `base_ref` used to
compute the review diff (issue #320).

`context-builder` diffs HEAD against `base_ref`, and callers may
deliberately pin `base_ref` to a frozen SHA (e.g. the merge-base at review
start) to avoid drift-polluted diffs from concurrently-merged sibling work.
That choice is correct for producing a clean diff, but it means
`check_stale_base_overlap` (issue #256) — which detects "this branch is
behind base_ref" — is structurally blind whenever `base_ref` is pinned to
the merge-base SHA: `git merge-base HEAD <base_ref>` trivially equals
`<base_ref>` itself when `base_ref` already *is* the merge-base, so the
"behind" check always reports false. This check closes that gap: it
independently re-resolves the target branch (ignoring any per-run `--base`
override, since that override is what may have pinned `base_ref` to a
frozen SHA in the first place) and runs `git merge-tree` against its live
tip, so it can detect real content conflicts a fixed-base_ref diff can
never see — including when resolving them incorrectly would silently
revert concurrently-merged sibling work.
"""

from __future__ import annotations

import re
import subprocess  # nosec B404
from collections.abc import Callable
from functools import partial

from check_stale_base_overlap import _anchor_by_path
from resolve_base_ref import resolve_base_ref

_CONFLICT_RE = re.compile(r"^CONFLICT \([^)]*\): .*\bMerge conflict in (.+)$")
# Structured "Conflicted file info" stage line, e.g.:
#   100644 a29bdeb434d874c9b1d8969c40c42161b03fafdc 1\tf.txt
# More stable than the free-text CONFLICT message and present for
# rename/delete conflicts too (see module Limitations).
_STAGE_LINE_RE = re.compile(r"^[0-7]{6} [0-9a-f]{7,64} [123]\t(.+)$")


def _default_runner(cmd: list[str], cwd: str = ".") -> str:
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)  # nosec B603 B607
    if result.returncode != 0:
        raise RuntimeError(
            f"Command {cmd} failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    return result.stdout.rstrip("\n")


def _default_merge_tree_runner(target_ref: str, repo_root: str) -> tuple[int, str]:
    result = subprocess.run(  # nosec B603 B607
        ["git", "merge-tree", "--write-tree", target_ref, "HEAD"],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout


def check_target_conflict(
    diff_payload: dict,
    config_path: str = ".adversarial-review.yaml",
    repo_root: str = ".",
    run_shell: Callable[[list[str]], str] | None = None,
    run_merge_tree: Callable[[str, str], tuple[int, str]] | None = None,
) -> list[dict]:
    """Return findings for paths where `git merge-tree` reports a content
    conflict between HEAD and the CURRENT tip of the target branch.

    The target branch is re-resolved via `resolve_base_ref(None, config_path)`
    — deliberately ignoring any per-run `--base` CLI override, since that
    override may have pinned `base_ref` to a frozen SHA for clean-diff
    purposes (see module docstring). Only `review.base_ref` from
    `config_path` (or the `origin/main` default) is used, so this check is
    blind if that config value itself is a non-branch SHA — a deliberate v1
    scope decision mirroring `check_stale_base_overlap`'s path-level-only
    scope (issue #256).

    Args:
        diff_payload: The parsed diff payload from normalize_diff.parse_diff(),
            used only to anchor findings to a real hunk range (never re-parsed
            or re-diffed).
        config_path: Path to `.adversarial-review.yaml`, passed through to
            `resolve_base_ref`.
        repo_root: Working directory for the `git merge-tree` call.
        run_shell: Optional callable (list[str]) -> str for testing, used for
            the `git rev-parse --verify` existence check. Defaults to
            subprocess with `cwd=repo_root`, so the guard checks the same repo
            `git merge-tree` runs against; raises RuntimeError on a non-zero
            exit (e.g. the target ref is not resolvable locally), consistent
            with the plugin's "never auto-fetch" policy (FM-1) — the caller is
            responsible for wrapping this call in try/except.
        run_merge_tree: Optional callable (target_ref, repo_root) ->
            (returncode, stdout) for testing. Defaults to subprocess.

    Returns:
        List of finding dicts. Empty when the merge is clean, when a
        non-zero exit has no parseable `CONFLICT (...): ... in <path>` line
        (conservative: do not invent findings from an unattributable error,
        mirroring `check_ruff_format`'s convention), or when a conflicted
        path has no resolvable anchor in diff_payload.

    Raises:
        RuntimeError: if `run_shell`'s `git rev-parse --verify` call fails,
            e.g. the target ref does not exist locally. Propagates to the
            caller per the enrichment-only exception contract (see
            `check_ruff_format` for the same convention).

    **Limitations (deliberate v1 scope, mirroring check_stale_base_overlap):**
    Requires git >= 2.38 for the two-argument `--write-tree` form of
    `git merge-tree`; on older git this call errors with no parseable
    `CONFLICT` line and the enrichment silently skips — indistinguishable
    from a clean merge in the returned result. Conflicted paths are parsed
    from both the free-text `CONFLICT (<type>): ... Merge conflict in
    <path>` messages and the structured tab-delimited "Conflicted file
    info" stage lines (`<mode> <object> <stage>\t<path>`), so rename/delete
    conflicts are also detected via the stage lines even when their
    free-text message does not end in `in <path>`. A shallow or partial
    local clone can make `git merge-tree`'s ancestor computation silently
    incorrect, the same class of limitation `check_stale_base_overlap`
    documents for `git merge-base`. Each call writes an unreferenced merge
    result tree into `.git/objects`; this relies on the environment's
    normal `git gc` housekeeping rather than doing its own cleanup.
    Consistent with the "never auto-fetch" policy (FM-1), this only
    operates on the already-resolved local target ref — it makes no
    network calls.
    """
    if run_shell is None:
        # Bind repo_root as cwd so the rev-parse existence guard checks the
        # SAME repo `git merge-tree` runs against (issue #320). Without this,
        # the guard resolves the target ref against the process cwd while
        # merge-tree runs in repo_root — when the two differ, the guard is
        # ineffective (a ref present in cwd but absent in repo_root passes the
        # guard, then merge-tree errors and is swallowed as a clean merge).
        run_shell = partial(_default_runner, cwd=repo_root)
    if run_merge_tree is None:
        run_merge_tree = _default_merge_tree_runner

    target_ref = resolve_base_ref(None, config_path)
    run_shell(["git", "rev-parse", "--verify", target_ref])

    returncode, stdout = run_merge_tree(target_ref, repo_root)
    if returncode == 0:
        return []

    conflicted_paths = sorted(
        {
            match.group(1).strip()
            for line in stdout.splitlines()
            if (match := _CONFLICT_RE.match(line.strip()))
        }
        | {
            match.group(1)
            for line in stdout.splitlines()
            if (match := _STAGE_LINE_RE.match(line))
        }
    )
    if not conflicted_paths:
        return []

    anchors = _anchor_by_path(diff_payload)
    findings: list[dict] = []
    for path in conflicted_paths:
        anchor = anchors.get(path)
        if anchor is None:
            continue
        findings.append(_make_finding(path, target_ref, anchor))
    return findings


def _make_finding(path: str, target_ref: str, anchor: tuple[int, int]) -> dict:
    start, end = anchor
    return {
        "file": path,
        "side": "new",
        "start_line": start,
        "end_line": end,
        "severity": "high",
        "title": f"Merge conflict with current `{target_ref}` tip in `{path}`",
        "explanation": (
            f"`git merge-tree` reports a content conflict between this branch "
            f"and the current tip of `{target_ref}` in `{path}`. This is "
            f"independent of the (possibly older) `base_ref` snapshot used for "
            f"this review's diff — resolving the conflict incorrectly could "
            f"silently revert work that landed on `{target_ref}` after this "
            f"branch diverged from it."
        ),
        "suggestion": (
            f"Merge or rebase onto current `{target_ref}` and resolve `{path}` "
            f"manually before merge — do not blindly take either side. Run the "
            f"full test suite against the merged/combined state before merging, "
            f"since it was not exercised together before now."
        ),
    }
