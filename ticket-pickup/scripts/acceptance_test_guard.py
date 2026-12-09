"""Controller checks around the untrusted acceptance-test sub-agent's output
(/ticket-pickup "Acceptance test persistence"), as deterministic code.

`baseline` snapshots git state before dispatch; `finalize` validates the
reported file, reverts stray changes, applies the token denylist, and stages
exactly the one file.

The denylist is best-effort and not a sandbox. Known gaps: a write to a
git-ignored file is not detected; non-Python extensions pass the Python-token
denylist, and its substring match is bypassed by aliased imports
(`from os import system`), `eval`/`exec` and `getattr`; git config, hooks and
`info/attributes` tampering is detected by hash, checked before any git call
that could run a planted filter (fsmonitor is also disabled), and on a change
the sweep and reverts are skipped (only the reported file is removed); the
config hash can false-positive when global config or shared hooks change
concurrently; edits to a file already untracked at baseline go undetected
(porcelain stays `??`, `git diff HEAD` excludes untracked). A moved HEAD
(sub-agent commit, reset or branch switch) blocks staging but is not undone.

The reported path is sub-agent output: pass it with `--reported-path-file`
(written by the controller, never through a shell) rather than
`--reported-path`."""

import hashlib
import json
import os
import re
from collections.abc import Callable
from typing import Any

from ticket_read import _default_run_shell  # pyright: ignore[reportPrivateUsage]

DENYLIST: tuple[str, ...] = (
    "subprocess",
    "os.system",
    "os.popen",
    "os.exec",
    "os.spawn",
    "socket",
    "requests",
    "urllib",
    "http.client",
    "ctypes",
    "importlib",
    "__import__",
    "shutil",
    "os.environ",
    "os.getenv",
)

_BASELINE = "acceptance-baseline.json"
_Shell = Callable[[list[str]], str]


def _git(root: str, run_shell: _Shell) -> Callable[..., str]:
    prefix = [
        "git",
        "-C",
        root,
        "--literal-pathspecs",
        "-c",
        "core.quotePath=false",
        "-c",
        "core.fsmonitor=false",
    ]
    return lambda *args: run_shell([*prefix, *args])


def _root(run_shell: _Shell) -> str:
    return run_shell(["git", "rev-parse", "--show-toplevel"]).rstrip("\n")


def _porcelain(git: Callable[..., str]) -> list[str]:
    fields = git(
        "status",
        "--porcelain=v1",
        "-z",
        "--untracked-files=all",
        "--ignore-submodules=dirty",
    ).split("\0")
    entries: list[str] = []
    i = 0
    while i < len(fields):
        rec = fields[i]
        i += 1
        if not rec:
            continue
        entries.append(rec)
        if ("R" in rec[:2] or "C" in rec[:2]) and i < len(fields) and fields[i]:
            entries.append(f"{rec[:2]} {fields[i]}")
            i += 1
    return entries


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(path: str) -> bytes:
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return b"\0unreadable"


def _head(git: Callable[..., str]) -> str:
    try:
        return git("rev-parse", "HEAD", "--symbolic-full-name", "HEAD").strip()
    except RuntimeError:
        return "\0unresolvable"


def _config_hash(root: str, git: Callable[..., str]) -> str:
    cfg = hashlib.sha256(git("config", "--list", "--show-origin").encode())
    hooks = os.path.join(root, git("rev-parse", "--git-path", "hooks").strip())
    # git runs hooks by name, so an execute-only directory still runs them.
    try:
        names = sorted(os.listdir(hooks))
    except OSError as exc:
        names = []
        cfg.update(f"\0{type(exc).__name__}".encode())
    for name in names:
        path = os.path.join(hooks, name)
        if os.path.isfile(path):
            cfg.update(name.encode())
            cfg.update(_read(path))
    attrs = os.path.join(
        root, git("rev-parse", "--git-path", "info/attributes").strip()
    )
    if os.path.isfile(attrs):
        cfg.update(_read(attrs))
    return cfg.hexdigest()


def _diff_hash(git: Callable[..., str]) -> str:
    return _sha(
        git(
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--ignore-submodules=dirty",
            "HEAD",
        ).encode()
    )


def _split(out: str) -> list[str]:
    return [p for p in out.split("\0") if p]


def baseline(run_dir: str, run_shell: _Shell = _default_run_shell) -> dict[str, str]:
    root = _root(run_shell)
    git = _git(root, run_shell)
    cfg = _config_hash(root, git)
    snapshot = {
        "porcelain": _porcelain(git),
        "staged": _split(git("diff", "--cached", "--name-only", "-z")),
        "diff_sha256": _diff_hash(git),
        "config_sha256": cfg,
        "head": _head(git),
    }
    os.makedirs(run_dir, exist_ok=True)
    with open(os.path.join(run_dir, _BASELINE), "w") as fh:
        json.dump(snapshot, fh)
    return {"status": "ok"}


def _result(
    status: str, path: str | None, reason: str | None, changed: str | None = None
) -> dict[str, object]:
    return {"status": status, "path": path, "reason": reason, "changed_hash": changed}


def _remove(path: str) -> None:
    if os.path.islink(path) or os.path.isfile(path):
        os.remove(path)


def _valid_target(
    root: str, git: Callable[..., str], pattern: re.Pattern[str], reported: str
) -> str | None:
    full = os.path.join(root, reported)
    real_root = os.path.realpath(root)
    rel = os.path.relpath(os.path.realpath(full), real_root)
    if (
        not pattern.fullmatch(os.path.basename(reported))
        or rel.startswith("..")
        or any(part.startswith(".") for part in rel.split(os.sep))
        or os.path.islink(full)
        or not os.path.isfile(full)
    ):
        return None
    untracked = _split(
        git("ls-files", "--others", "--exclude-standard", "-z", "--", rel)
    )
    return rel if untracked == [rel] else None


def _path(entry: str) -> str:
    return entry[3:]


def _revert(root: str, git: Callable[..., str], paths: list[str]) -> list[str]:
    failed: list[str] = []
    for p in paths:
        try:
            if git("ls-tree", "HEAD", "--", p).strip():
                git("restore", "--source=HEAD", "--staged", "--worktree", "--", p)
            else:
                git("rm", "--cached", "-f", "-q", "--ignore-unmatch", "--", p)
                _remove(os.path.join(root, p))
        except (RuntimeError, OSError):
            failed.append(p)
    return failed


def _check_target(
    root: str,
    git: Callable[..., str],
    rel: str,
    base: dict[str, Any],
) -> dict[str, object]:
    current = _porcelain(git)
    base_entries = set(base["porcelain"])
    delta = [e for e in current if e not in base_entries and e != f"?? {rel}"]
    current_paths = {_path(e) for e in current}
    removed = [
        p
        for p in dict.fromkeys(_path(e) for e in base["porcelain"])
        if p not in current_paths
    ]
    changed = "diff" if _diff_hash(git) != base["diff_sha256"] else None
    if delta or removed or changed:
        base_paths = {_path(e) for e in base_entries}
        extras = list(
            dict.fromkeys(_path(e) for e in delta if _path(e) not in base_paths)
        )
        failed = _revert(root, git, extras)
        parts = []
        if extras:
            parts.append("extra paths: " + ", ".join(extras))
        if changed:
            parts.append(f"{changed} hash changed")
        if delta and not parts:
            parts.append("porcelain changed: " + ", ".join(_path(e) for e in delta))
        if removed:
            parts.append("removed since baseline: " + ", ".join(removed))
        if failed:
            parts.append("revert failed: " + ", ".join(failed))
        return _result("not-committed", rel, "; ".join(parts), changed)

    with open(os.path.join(root, rel), errors="replace") as fh:
        text = fh.read()
    for token in DENYLIST:
        if token in text:
            return _result("not-committed", rel, f"denylisted token: {token}")

    git("add", "--", rel)
    listed = _split(git("diff", "--cached", "--no-renames", "--name-only", "-z"))
    if listed != [rel]:
        extras = [p for p in listed if p != rel]
        git("restore", "--staged", "--", *extras, rel)
        return _result("not-committed", rel, "extra staged paths: " + ", ".join(extras))
    return _result("staged", rel, None)


def finalize(
    run_dir: str,
    ticket: int,
    reported_path: str | None,
    run_shell: _Shell = _default_run_shell,
) -> dict[str, object]:
    with open(os.path.join(run_dir, _BASELINE)) as fh:
        base: dict[str, Any] = json.load(fh)
    root = _root(run_shell)
    git = _git(root, run_shell)
    # Checked first: git status/diff/restore can run a filter driver the
    # sub-agent planted in config or info/attributes.
    config_changed = _config_hash(root, git) != base["config_sha256"]
    changed = "config" if config_changed else None
    head_moved = _head(git) != base["head"]
    moved = "; HEAD moved since baseline" if head_moved else ""
    pattern = re.compile(
        rf"test_issue_{ticket}_acceptance\.(?:tftest\.hcl|(?:test|spec)\.[A-Za-z0-9]+|[A-Za-z0-9]+)"
    )
    rel = _valid_target(root, git, pattern, reported_path) if reported_path else None

    if rel is None:
        keep = (
            {reported_path, os.path.normpath(reported_path)}
            if reported_path
            else set[str]()
        )
        seen = {_path(e) for e in base["porcelain"]}
        for entry in [] if config_changed else _porcelain(git):
            p = _path(entry)
            if (
                p in seen
                or not pattern.fullmatch(os.path.basename(p))
                or git("ls-tree", "HEAD", "--", p).strip()
            ):
                continue
            git("rm", "--cached", "-f", "-q", "--ignore-unmatch", "--", p)
            if p not in keep:
                _remove(os.path.join(root, p))
        if reported_path is None:
            return _result("skipped", None, "no reported path" + moved, changed)
        return _result(
            "not-committed", reported_path, "invalid reported path" + moved, changed
        )

    if any(_path(e) == rel for e in base["porcelain"]):
        return _result(
            "skipped", rel, "target path has uncommitted changes" + moved, changed
        )

    outcome: dict[str, object] = {}
    try:
        outcome = (
            _result(
                "not-committed",
                rel,
                "config hash changed; target removed, no sweep or revert",
                changed,
            )
            if config_changed
            else _result("not-committed", rel, "HEAD moved since baseline")
            if head_moved
            else _check_target(root, git, rel, base)
        )
    finally:
        if outcome.get("status") != "staged":
            _remove(os.path.join(root, rel))
            git("rm", "--cached", "-f", "-q", "--ignore-unmatch", "--", rel)
    return outcome


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="acceptance_test_guard")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("baseline")
    b.add_argument("--run-dir", required=True)
    f = sub.add_parser("finalize")
    f.add_argument("--run-dir", required=True)
    f.add_argument("--ticket", required=True, type=int)
    reported = f.add_mutually_exclusive_group()
    reported.add_argument("--reported-path", default=None)
    reported.add_argument("--reported-path-file", default=None)
    args = parser.parse_args(argv)

    try:
        if args.command == "baseline":
            result: dict[str, Any] = baseline(args.run_dir)
        else:
            path = args.reported_path
            if args.reported_path_file:
                with open(args.reported_path_file) as fh:
                    path = fh.read().rstrip("\n") or None
            result = finalize(args.run_dir, args.ticket, path)
    except Exception as exc:  # noqa: BLE001 — never-crash backstop, mirrors ticket_read.main
        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}))
        return 1

    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
