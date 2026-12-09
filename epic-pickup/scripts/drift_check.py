"""Read-only drift check for /epic-pickup: compares each node branch with
origin/main via `git merge-tree` and reports textual conflicts."""

import json
import os
import re
import subprocess  # nosec B404
import sys
from collections.abc import Callable

_ALLOWLIST = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/-]*$")
_FETCH_TIMEOUT_SECONDS = 120
_LOCAL_TIMEOUT_SECONDS = 30
_Run = Callable[[list[str]], tuple[int, str]]
_MAIN = "refs/remotes/origin/main"


def _default_run(cmd: list[str]) -> tuple[int, str]:
    try:
        result = subprocess.run(  # nosec B603 B607
            cmd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=_FETCH_TIMEOUT_SECONDS
            if cmd[1:2] == ["fetch"]
            else _LOCAL_TIMEOUT_SECONDS,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except (subprocess.TimeoutExpired, OSError):
        return -1, ""
    return result.returncode, result.stdout


def _conflict_files(out: str) -> list[str]:
    lines = out.splitlines()[1:]
    return lines[: lines.index("") + 1] if "" in lines else lines


def _check(
    branches: list[str],
    run: _Run,
    emit: Callable[[str], None],
    counts: dict[str, int],
) -> None:
    if not branches:
        emit("Drift: unknown — no branches to check")
        return
    if run(["git", "fetch", "origin"])[0] != 0:
        emit("Drift: unknown — could not fetch origin")
        return
    counts["total"] = len(branches)
    for b in branches:
        if not _ALLOWLIST.fullmatch(b):
            emit(f"check failed: {b} (invalid branch name)")
            counts["failed"] += 1
            continue
        ref = f"refs/remotes/origin/{b}"
        if run(["git", "rev-parse", "--verify", "-q", ref])[0] != 0:
            ref = f"refs/heads/{b}"
            if run(["git", "rev-parse", "--verify", "-q", ref])[0] != 0:
                emit(f"check failed: {b} (branch not found)")
                counts["failed"] += 1
                continue
        rc, out = run(["git", "merge-tree", "--write-tree", "--name-only", _MAIN, ref])
        if rc == 1:
            counts["conflicts"] += 1
            emit(f"drift: {b}")
            for name in _conflict_files(out):
                emit(name)
        elif rc != 0:
            counts["failed"] += 1
            emit(
                f"check failed: {b} (exit {rc}; "
                "needs git >= 2.38 and an existing branch)"
            )
    n, c, f = counts["total"], counts["conflicts"], counts["failed"]
    if c:
        emit(
            f"Drift: {c}/{n} node branch(es) conflict with origin/main ({f} unchecked)"
        )
    elif f:
        emit(f"Drift: unknown — {f}/{n} check(s) failed")
    else:
        emit(f"Drift: none — all {n} node branch(es) merge cleanly into origin/main.")


def check(branches: list[str], run: _Run) -> tuple[list[str], dict[str, int]]:
    lines: list[str] = []
    counts = {"conflicts": 0, "failed": 0, "total": 0}
    _check(branches, run, lines.append, counts)
    return lines, counts


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    counts = {"conflicts": 0, "failed": 0, "total": 0}
    if len(args) == 2 and args[0] == "--branches":
        branches = [b for b in args[1].split(",") if b]
        try:
            _check(branches, _default_run, print, counts)
        except Exception as exc:  # noqa: BLE001
            print(f"Drift: unknown — {type(exc).__name__}: {exc}")
    else:
        print("Drift: unknown — usage: --branches CSV required")
    print(json.dumps(counts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
