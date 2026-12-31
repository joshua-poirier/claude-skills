"""Lint gate for /ticket-pickup and /epic-pickup: runs `make -k lint` on head
and, only if head fails, on the merge-base, then reports diagnostics that are
new in files the branch changed (or, failing that, make targets that fail only
on head). Prints one JSON line and exits 0 (usage errors exit 2)."""

import argparse
import json
import os
import re
import signal
import subprocess  # nosec B404
import sys
import tempfile
from collections import Counter

_DIAG = re.compile(
    r"^\s*(?!-->)(?P<path>[^\s:][^:]*):\d+(?::\d+)?(?P<sep>:| -) ?(?P<msg>.+)$"
)
# Header line that a following ` --> path:line:col` belongs to (typos, ruff full).
_LOC_HEADER = re.compile(r"^(?:error: |(?=[A-Z]+\d+ ))(?P<msg>.+)$")
_TYPOS_LOC = re.compile(r"^\s*--> (?P<path>[^:]+):\d+:\d+")
_SEVERITY = re.compile(r"^(?:error|warning): ")
_MAKE_RECIPE_FAILED = re.compile(r"^\S+:\d+: recipe for target '.+' failed$")
_LINT_TARGET = re.compile(r"^lint:", re.M)
_FAILED_TARGET = re.compile(
    r"^make(?:\[\d+\])?: \*\*\* \[(?:[^\]]*?:\d+: )?(?P<target>[^\]]+)\] Error \d+",
    re.M,
)
_LINT_TIMEOUT_SECONDS = 600
_GIT_TIMEOUT_SECONDS = 60
_TAIL_LINES = 20

Key = tuple[str, str]


def _normalise(path: str, root: str) -> str:
    if os.path.isabs(path):
        path = os.path.realpath(path)
        if path == root or path.startswith(root + os.sep):
            path = os.path.relpath(path, root)
    return os.path.normpath(path)


def parse(output: str, root: str) -> Counter[Key]:
    root = os.path.realpath(root)
    found: Counter[Key] = Counter()
    pending: str | None = None
    for line in output.splitlines():
        loc = _TYPOS_LOC.match(line)
        if loc and pending is not None:
            found[(_normalise(loc.group("path"), root), pending)] += 1
            pending = None
            continue
        header = _LOC_HEADER.match(line)
        pending = header.group("msg") if header else None
        diag = _DIAG.match(line)
        if diag and not _MAKE_RECIPE_FAILED.match(line):
            msg = diag.group("msg")
            if diag.group("sep") == " -":
                msg = _SEVERITY.sub("", msg)
            found[(_normalise(diag.group("path"), root), msg)] += 1
    return found


def new_errors(base: Counter[Key], head: Counter[Key], changed: set[str]) -> list[str]:
    return sorted(
        f"{path}: {msg}"
        for (path, msg), count in (head - base).items()
        if path in changed
        for _ in range(count)
    )


def failed_targets(output: str) -> set[str]:
    return set(_FAILED_TARGET.findall(output))


def _run_lint(cwd: str, env: dict[str, str]) -> tuple[int, str]:
    proc = subprocess.Popen(  # nosec B603 B607
        ["make", "-k", "lint"],
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        start_new_session=True,
    )
    try:
        out, _ = proc.communicate(timeout=_LINT_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise
    return proc.returncode, out


def _git(*args: str) -> str:
    return subprocess.run(  # nosec B603 B607
        ["git", *args],
        check=True,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=_GIT_TIMEOUT_SECONDS,
    ).stdout.strip()


def _emit(
    status: str,
    new: list[str] | None = None,
    preexisting: int = 0,
    reason: str | None = None,
    tail: str = "",
) -> None:
    if status == "unavailable":
        print(reason, file=sys.stderr)
        lines = tail.splitlines()[-_TAIL_LINES:]
        if lines:
            print("\n".join(lines), file=sys.stderr)
    print(
        json.dumps(
            {
                "status": status,
                "new": new or [],
                "preexisting": preexisting,
                "reason": reason,
            }
        )
    )


def _base_lint(sha: str, cwd: str) -> tuple[int, str, str]:
    mb = _git("merge-base", sha, "HEAD")
    _git("worktree", "prune")
    env = dict(os.environ)
    venv = os.path.join(cwd, ".venv")
    if os.path.isdir(venv):
        env["UV_NO_SYNC"] = "1"
        env["UV_PROJECT_ENVIRONMENT"] = venv
    with tempfile.TemporaryDirectory() as wt:
        _git("worktree", "add", "--detach", wt, mb)
        try:
            code, out = _run_lint(wt, env)
            return code, out, os.path.realpath(wt)
        finally:
            try:
                _git("worktree", "remove", "--force", wt)
            except Exception:  # nosec B110
                pass


def _gate(base_ref: str) -> None:
    cwd = os.getcwd()
    try:
        with open("Makefile", encoding="utf-8", errors="replace") as fh:
            has_target = bool(_LINT_TARGET.search(fh.read()))
    except OSError:
        has_target = False
    if not has_target:
        return _emit("skipped", reason="no Makefile lint target")

    code, head_out = _run_lint(cwd, dict(os.environ))
    if code == 0:
        return _emit("ok")
    head = parse(head_out, cwd)
    if not head:
        return _emit(
            "unavailable",
            reason="head lint failed with no parseable diagnostics",
            tail=head_out,
        )

    try:
        sha = _git(
            "rev-parse", "--verify", "--end-of-options", f"{base_ref}^{{commit}}"
        )
    except subprocess.CalledProcessError:
        return _emit("unavailable", reason="base ref not resolvable")

    base_code, base_out, wt = _base_lint(sha, cwd)
    base = parse(base_out, wt)
    if base_code != 0 and not base:
        return _emit(
            "unavailable",
            reason="base lint failed with no parseable diagnostics",
            tail=base_out,
        )

    changed = {
        os.path.normpath(p)
        for p in _git("diff", "--name-only", "-z", f"{sha}...HEAD").split("\0")
        if p
    }
    new = new_errors(base, head, changed)
    # A target failing only on head is new even when its output is unparseable,
    # unless head's new diagnostics all sit in untracked files.
    untracked = {
        os.path.normpath(p) for p in _git("ls-files", "--others", "-z").split("\0") if p
    }
    fresh = {path for path, _ in head - base}
    if not new and (not fresh or fresh - untracked):
        new = [
            f"make {t}: fails on head only"
            for t in sorted(failed_targets(head_out) - failed_targets(base_out))
        ]
    preexisting = sum(min(n, base[k]) for k, n in head.items() if k[0] in changed)
    _emit("new-errors" if new else "ok", new, preexisting)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    args = parser.parse_args(argv)
    try:
        _gate(args.base)
    except subprocess.TimeoutExpired:
        _emit("unavailable", reason="lint timed out")
    except subprocess.CalledProcessError as exc:
        _emit("unavailable", reason=f"git failed: {exc.cmd}")
    except Exception as exc:  # nosec B110
        _emit("unavailable", reason=str(exc) or type(exc).__name__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
