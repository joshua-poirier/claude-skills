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
import subprocess  # nosec B404
import sys
from typing import TypedDict


class GitState(TypedDict):
    head: str
    branch: str
    worktrees: list[str]
    status: list[str]


def capture_git_state() -> GitState:
    """Snapshot the repo's HEAD commit, checked-out branch, worktree list,
    and `git status --porcelain` output (staged/unstaged/untracked entries).

    Raises subprocess.CalledProcessError / FileNotFoundError / OSError on any
    git failure (empty repo, no git binary, transient index lock), and
    UnicodeDecodeError if git's output isn't valid in the platform's
    preferred text encoding (e.g. an unusual branch or worktree name). This
    function is intentionally not the fail-open boundary — the CLI's
    `snapshot` branch in `__main__` below is, mirroring resolve_model.py's
    fail-open convention: the pure/library layer stays honest about errors,
    the CLI layer decides how the caller should degrade.
    """

    def _git(*args: str) -> str:
        # Raw stdout, no strip(): porcelain status lines are position-
        # sensitive (an unstaged modification is " M path" — stripping the
        # whole output eats the first line's leading space, corrupting its
        # XY field and shifting the path extraction in _status_paths).
        # Callers that want a scalar strip at the call site.
        return subprocess.run(  # nosec B603 B607
            ["git", *args], capture_output=True, text=True, check=True
        ).stdout

    head = _git("rev-parse", "HEAD").strip()
    branch = _git("branch", "--show-current").strip()
    worktree_lines = _git("worktree", "list", "--porcelain").splitlines()
    worktrees = [
        line.split(" ", 1)[1] for line in worktree_lines if line.startswith("worktree ")
    ]
    status = _git("status", "--porcelain").splitlines()
    return {"head": head, "branch": branch, "worktrees": worktrees, "status": status}


def _status_paths(line: str) -> list[str]:
    """Extract the path component(s) of one `git status --porcelain` line
    for exclusion matching: `XY PATH`, or `XY ORIG -> PATH` for renames.

    ponytail: strips surrounding quotes but does not decode git's C-style
    escape sequences (paths with quotes/backslashes/non-ASCII bytes), so an
    `--exclude` for such a path may not match — that failure mode is
    fail-closed (a spurious, operator-visible violation), never a bypass.
    Upgrade path: full C-quote decoding if anyone ever names a plan file
    that way.
    """
    body = line[3:]
    parts = body.split(" -> ") if " -> " in body else [body]
    return [p.strip('"') for p in parts]


def diff_git_state(
    before: GitState, after: GitState, exclude: tuple[str, ...] = ()
) -> dict[str, object]:
    """Compare two capture_git_state() snapshots taken around one dispatch.

    `exclude` names working-tree paths (as git prints them, relative to the
    repo root) whose status changes are legitimate and must not trip the
    guard — the plan file at the plan-reviser dispatch site (its one
    legitimate write). Exclusion applies only to the status fingerprint;
    HEAD/branch/worktree mutations are never excludable, and a rename line
    is excluded only if every path it names is excluded.

    ponytail: this is a repo-wide snapshot with no attribution to the
    dispatched agent — an operator running `git` commands themselves while
    a dispatch is in flight (likely during Phase 2's multi-minute parallel
    wait) trips this exactly like a rogue agent would. Upgrade path: none
    cheap: attribution would need per-process tracking (e.g. a wrapping
    namespace/container), out of scope for this ticket. SKILL.md's
    violation message asks the operator to rule this out first.

    ponytail: point-in-time comparison only, over plain on-disk JSON files
    with no tamper-evidence — an agent capable of the harness-restriction
    bypass this guard exists to catch (#422) is equally capable of two
    escapes: (1) reverting its own mutation before returning (commit then
    `git reset --hard`, or `git worktree add` then `git worktree remove`)
    so the real `before`/`after` snapshots legitimately match, or (2)
    simply overwriting `integrity-after.json` on disk with a copy of
    `integrity-before.json` (or any other self-consistent forgery) before
    returning, bypassing `capture_git_state()` entirely — no git command
    needed. Neither is caught: `reasons` is empty and `violated` is
    `False` either way. Upgrade path: for (1), diff `git reflog show HEAD`
    (reflog entries survive a `reset --hard`) and detect worktree churn as
    any add+remove pair, not just a net change in the final
    `git worktree list`; for (2), bind each snapshot to its dispatch with
    an HMAC keyed by a run-scoped secret never exposed to the dispatched
    agent, or write snapshots outside the agent's writable scope entirely.
    Both are out of scope for this ticket — this guard is a best-effort
    detector, not a tamper-proof one (see SKILL.md's "Residual limitation"
    paragraph).
    """
    reasons: list[str] = []
    if before["head"] != after["head"]:
        # head is a hex SHA in the honest path, but in `diff` mode the
        # snapshots are read from on-disk JSON the dispatched agent could
        # forge (see the escape documented above) — sanitize like every
        # other agent-influenced value embedded in `reasons`.
        reasons.append(
            f"HEAD moved: {_sanitize(before['head'])} -> {_sanitize(after['head'])}"
        )
    if before["branch"] != after["branch"]:
        reasons.append(
            f"checked-out branch changed: {_sanitize(before['branch'])!r} -> "
            f"{_sanitize(after['branch'])!r}"
        )
    new_worktrees = sorted(set(after["worktrees"]) - set(before["worktrees"]))
    if new_worktrees:
        reasons.append(
            f"new git worktree(s) created: {[_sanitize(w) for w in new_worktrees]}"
        )
    excluded = set(exclude)

    def _keep(line: str) -> bool:
        # A line is excluded only when ALL its paths are excluded: an
        # any-match drop would let a rename line silently pass whenever
        # the plan path appears on either side ("R  plan.md -> stolen.md",
        # or a rename of some other tracked file TO the plan path, masking
        # that file's disappearance). The plan-reviser never legitimately
        # renames, so all-match has no false-positive cost.
        return not all(path in excluded for path in _status_paths(line))

    before_status = {line for line in before["status"] if _keep(line)}
    after_status = {line for line in after["status"] if _keep(line)}
    appeared = sorted(after_status - before_status)
    disappeared = sorted(before_status - after_status)
    if appeared or disappeared:
        # Disappearance matters too: a rogue `git checkout -- <file>` or
        # `git stash` destroying the operator's uncommitted work removes
        # status lines without adding any.
        changes = [f"+{_sanitize(line)}" for line in appeared] + [
            f"-{_sanitize(line)}" for line in disappeared
        ]
        reasons.append(
            f"working-tree status changed (git status --porcelain): {changes}"
        )
    return {"violated": bool(reasons), "reasons": reasons}


def _sanitize(value: str, max_len: int = 200) -> str:
    """Cap length and strip non-printable characters from a git-derived
    value before it's embedded in a `reasons` string.

    `reasons` is echoed to the operator's terminal AND, per SKILL.md's
    "## Working-tree integrity guard" section, written verbatim into
    `detail.integrity_reasons` of a run-metrics record committed by default
    to `adversarial-plan-review-log/`. Branch names and worktree paths
    originate from the dispatched agent this guard exists to catch already
    ignoring its declared restrictions (#422) — by construction, an
    untrusted value it could otherwise use to smuggle an oversized or
    control-character-laden payload into permanent git history.
    """
    cleaned = "".join(ch if ch.isprintable() else "?" for ch in value)
    if len(cleaned) > max_len:
        suffix = "...(truncated)"
        if max_len <= len(suffix):
            # The suffix itself doesn't fit within max_len — appending it
            # would make output longer than the uncapped input for large
            # inputs. Hard-truncate with no suffix rather than violate the
            # length cap this function exists to enforce.
            cleaned = cleaned[:max_len]
        else:
            cleaned = cleaned[: max_len - len(suffix)] + suffix
    return cleaned


if __name__ == "__main__":
    # `python3 integrity_guard.py snapshot` -> GitState JSON on stdout.
    # `python3 integrity_guard.py diff <before.json> <after.json>
    #  [--exclude <path>]...` -> {"violated": bool, "reasons": [...]} JSON on
    # stdout. Mirrors resolve_model.py's `__main__` convention so SKILL.md
    # gets one copyable runnable command instead of an inline `python3 -c`
    # heredoc.
    USAGE = (
        "usage: integrity_guard.py snapshot | "
        "integrity_guard.py diff <before.json> <after.json> [--exclude <path>]..."
    )
    if len(sys.argv) == 2 and sys.argv[1] == "snapshot":
        try:
            print(json.dumps(capture_git_state()))
        except (subprocess.CalledProcessError, OSError, UnicodeDecodeError) as exc:
            # Fail-open boundary: SKILL.md's guard section treats a non-zero
            # exit here as "warn and proceed ungated for this one dispatch",
            # the same fail-open pattern resolve_model.py/the estimator use
            # elsewhere in this file — a transient git error should not take
            # down the whole run. UnicodeDecodeError covers `git` output
            # (branch/worktree names) that isn't valid in subprocess's
            # text-mode decoding.
            print(f"integrity_guard snapshot failed: {exc}", file=sys.stderr)
            sys.exit(1)
    elif len(sys.argv) >= 4 and sys.argv[1] == "diff":
        rest = sys.argv[2:]
        positional: list[str] = []
        excludes: list[str] = []
        i = 0
        while i < len(rest):
            if rest[i] == "--exclude":
                if i + 1 >= len(rest):
                    print(USAGE, file=sys.stderr)
                    sys.exit(1)
                excludes.append(rest[i + 1])
                i += 2
            else:
                positional.append(rest[i])
                i += 1
        if len(positional) != 2:
            print(USAGE, file=sys.stderr)
            sys.exit(1)
        try:
            with open(positional[0], encoding="utf-8") as f:
                before_state = json.load(f)
            with open(positional[1], encoding="utf-8") as f:
                after_state = json.load(f)
            result = diff_git_state(before_state, after_state, tuple(excludes))
            print(json.dumps(result))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            # Same fail-open boundary as the snapshot branch above: a missing
            # or malformed snapshot file is a guard malfunction, not evidence
            # of a violation. TypeError covers syntactically-valid JSON that
            # isn't a dict (e.g. a top-level `[]` or `null`), which parses
            # cleanly but raises on the before["head"] / after["head"] lookups
            # inside diff_git_state(). ValueError covers both json.JSONDecodeError
            # (a subclass of it) and UnicodeDecodeError from a snapshot file
            # containing bytes invalid under the "utf-8" encoding.
            print(f"integrity_guard diff failed: {exc}", file=sys.stderr)
            sys.exit(1)
    else:
        print(USAGE, file=sys.stderr)
        sys.exit(1)
