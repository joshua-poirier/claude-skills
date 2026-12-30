"""Merge a batch of PR heads into a throwaway worktree and run lint and tests.

Prints one JSON report attributing failures to the PRs that cause them. Run from
the repository root with `gh` authenticated:

    integrate_batch.py --default main --prs 12,15
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess  # nosec B404
import sys
import tempfile
import time
from pathlib import Path

REF_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/-]*$")
ID_RE = re.compile(r"^(?:FAILED|ERROR) (.+?)(?: - |$)", re.M)
LINT_RE = re.compile(r"^\s*(?:--> )?([\w./-]+\.\w+):\d+(?::\d+)?(.*)$", re.M)
NOT_FOUND_RE = re.compile(r"not found: (\S+)")
STRIPPED_ENV = ("GH_TOKEN", "GITHUB_TOKEN", "SSH_AUTH_SOCK")
SECRET_ENV_RE = re.compile(
    r"TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|API_?KEY|^AWS_|^ANTHROPIC_", re.I
)
MAX_IDS = 50
STALE_SECONDS = 86400
TIMEOUTS = {"lint": 1800, "test": 5400, "attribution": 1800}
# Under the 7200s Bash background limit the skill runs this with, leaving cleanup time.
BUDGET_SECONDS = 6600


_ACTIVE: set[subprocess.Popen] = set()
_REPORT: dict = {}


def _kill_group(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _on_sigterm(*_) -> None:
    for proc in list(_ACTIVE):
        _kill_group(proc)
    if _REPORT:
        print(json.dumps({**_REPORT, "note": "terminated (partial report)"}, indent=2))
    sys.exit(143)


def _run(cmd, cwd, env, timeout):
    proc = subprocess.Popen(  # nosec B603 B607
        cmd,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    _ACTIVE.add(proc)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        out, err = proc.communicate()
        raise subprocess.TimeoutExpired(cmd, timeout, output=out, stderr=err) from None
    finally:
        _ACTIVE.discard(proc)
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _text(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value or ""


def _child_env(cache_dir: Path) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in STRIPPED_ENV and not SECRET_ENV_RE.search(k)
    }
    env.setdefault("UV_CACHE_DIR", str(cache_dir))
    return env


def _prune(base: Path, repo: Path, runner) -> None:
    runner(["git", "worktree", "prune"], repo, None, 120)
    for old in base.glob("integration-*"):
        try:
            if time.time() - old.stat().st_mtime > STALE_SECONDS:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            continue


def _ids(output: str) -> list[str]:
    seen: dict[str, None] = {}
    for found in ID_RE.findall(output):
        if not found.startswith("-"):
            seen.setdefault(found)
    return list(seen)


def _locations(output: str, root: Path) -> dict[str, set[str]]:
    """Lint messages per file, line numbers dropped so shifted lines still match."""
    prefixes = {f"{root}/", f"{root.resolve()}/", "./"}
    found: dict[str, set[str]] = {}
    for loc, message in LINT_RE.findall(output):
        for prefix in prefixes:
            loc = loc.removeprefix(prefix)
        found.setdefault(loc, set()).add(message.strip())
    return found


def integrate(
    default, prs, runner=None, repo=None, timeouts=None, budget=BUDGET_SECONDS
) -> dict:
    runner = runner or _run
    end = time.monotonic() + budget
    repo = Path(repo or Path.cwd())
    limits = {**TIMEOUTS, **(timeouts or {})}
    if not REF_RE.fullmatch(default):
        raise ValueError(f"invalid default branch {default!r}")

    base = repo / ".context" / "tmp"
    base.mkdir(parents=True, exist_ok=True)
    _prune(base, repo, runner)
    tmp = Path(tempfile.mkdtemp(prefix="integration-", dir=base))
    logs = tmp / "logs"
    logs.mkdir()
    env = _child_env(base / "uv-cache")
    worktrees: list[Path] = []
    report: dict = {
        "merged": [],
        "conflicts": [],
        "skipped": [],
        "lint": None,
        "test": None,
        "logs": str(logs),
    }
    global _REPORT
    _REPORT = report

    def git(*args, cwd=repo, timeout=300):
        return runner(["git", *args], cwd, None, timeout)

    def add_worktree(name: str, ref: str) -> Path:
        path = tmp / name
        proc = git("worktree", "add", "--detach", str(path), ref)
        if proc.returncode != 0:
            raise RuntimeError(f"worktree add failed: {_text(proc.stderr).strip()}")
        worktrees.append(path)
        return path

    def step(name: str, cmd: list[str], cwd: Path, timeout: int):
        remaining = int(end - time.monotonic())
        try:
            if remaining <= 0:
                raise subprocess.TimeoutExpired(cmd, 0)
            proc = runner(cmd, cwd, env, min(timeout, remaining))
        except subprocess.TimeoutExpired as exc:
            if remaining < timeout:
                report["budget"] = f"{budget}s run budget spent; {name} cut short"
            (logs / f"{name}.log").write_text(
                _text(exc.stdout) + _text(exc.stderr), encoding="utf-8"
            )
            return None, ""
        out = _text(proc.stdout) + _text(proc.stderr)
        (logs / f"{name}.log").write_text(out, encoding="utf-8")
        return proc.returncode, out

    try:
        fetched = git("fetch", "origin", f"+{default}:refs/integration/default")
        if fetched.returncode != 0:
            raise RuntimeError(f"fetch failed: {_text(fetched.stderr).strip()}")

        heads: dict[int, dict] = {}
        for number in prs:
            skip = report["skipped"]
            proc = runner(
                [
                    "gh",
                    "pr",
                    "view",
                    str(number),
                    "--json",
                    "headRefName,headRefOid,url,isCrossRepository",
                ],
                repo,
                None,
                120,
            )
            if proc.returncode != 0:
                skip.append(f"{number}: skipped ({_text(proc.stderr).strip()})")
                continue
            try:
                info = json.loads(proc.stdout)
            except ValueError:
                skip.append(f"{number}: skipped (unparsable gh output)")
                continue
            if info.get("isCrossRepository"):
                skip.append(f"{number}: skipped (fork)")
            elif not REF_RE.fullmatch(info.get("headRefName", "")):
                skip.append(f"{number}: skipped (invalid branch name)")
            else:
                heads[number] = info

        merged_wt = None
        order: list[int] = []
        for number, info in heads.items():
            ref = f"refs/integration/pr-{number}"
            fetched = git("fetch", "origin", f"+{info['headRefName']}:{ref}")
            if fetched.returncode != 0:
                report["skipped"].append(
                    f"{number}: skipped (fetch failed: {_text(fetched.stderr).strip()})"
                )
                continue
            if merged_wt is None:
                merged_wt = add_worktree("merged", "refs/integration/default")
            proc = git(
                "-c",
                "user.name=integrate",
                "-c",
                "user.email=integrate@localhost",
                "-c",
                "commit.gpgsign=false",
                "merge",
                "--no-edit",
                "--no-verify",
                info["headRefOid"],
                cwd=merged_wt,
            )
            if proc.returncode == 0:
                report["merged"].append(info["url"])
                order.append(number)
                continue
            unmerged = git("diff", "--name-only", "--diff-filter=U", cwd=merged_wt)
            conflicted = (
                "CONFLICT" in _text(proc.stdout) or _text(unmerged.stdout).strip()
            )
            git("merge", "--abort", cwd=merged_wt)
            if conflicted:
                report["conflicts"].append(info["url"])
            else:
                report["skipped"].append(
                    f"{number}: error: {_text(proc.stderr).strip()}"
                )

        if not order or merged_wt is None:
            report["note"] = "nothing to integrate"
            return report

        touched: dict[int, set[str]] = {}
        for number in order:
            diff = git(
                "diff",
                "--name-only",
                f"refs/integration/default...{heads[number]['headRefOid']}",
            )
            touched[number] = set(_text(diff.stdout).split())

        def urls(numbers) -> list[str]:
            return [heads[n]["url"] for n in numbers]

        # -k so every lint prerequisite runs, not just those before the first failure.
        lint_cmd = ["make", "-k", "lint"]
        code, out = step("lint", lint_cmd, merged_wt, limits["lint"])
        report["lint"] = {"status": _status(code), "failures": []}
        if code not in (0, None):
            locations = _locations(out, merged_wt)
            base_wt = add_worktree("baseline-lint", "refs/integration/default")
            base_code, base_out = step(
                "lint-baseline", lint_cmd, base_wt, limits["lint"]
            )
            baseline = _locations(base_out, base_wt) if base_code else {}
            for loc, messages in locations.items():
                owners = [n for n in order if loc in touched[n]]
                if loc in baseline and (not owners or messages <= baseline[loc]):
                    entry = {"location": loc, "baseline": True}
                elif owners:
                    entry = {"location": loc, "prs": urls(owners)}
                else:
                    entry = {"location": loc, "interaction": True}
                report["lint"]["failures"].append(entry)
            # Always kept: bandit and ruff-format failures have no path:line.
            report["lint"]["tail"] = "\n".join(out.splitlines()[-40:])

        code, out = step("test", ["make", "test"], merged_wt, limits["test"])
        report["test"] = {"status": _status(code), "failures": []}
        if code in (0, None):
            return report
        ids = _ids(out)
        if not ids:
            report["test"]["note"] = "no test ids parsed"
            report["test"]["tail"] = "\n".join(out.splitlines()[-40:])
        elif any("::" not in i for i in ids):
            report["test"]["note"] = "attribution skipped: collection error"
        else:
            _attribute(report, ids, order, heads, add_worktree, step, limits, repo)
        return report
    finally:
        for path in worktrees:
            try:
                git("worktree", "remove", "--force", str(path))
            except subprocess.TimeoutExpired:
                pass
            shutil.rmtree(path, ignore_errors=True)
        try:
            git("worktree", "prune")
        except subprocess.TimeoutExpired:
            pass


def _status(code) -> str:
    return "timed out" if code is None else "pass" if code == 0 else "fail"


def _attribute(report, ids, order, heads, add_worktree, step, limits, repo) -> None:
    uv = (repo / "uv.lock").exists()
    prefix = ["uv", "run", "--frozen", "pytest"] if uv else ["pytest"]
    batch = ids[:MAX_IDS]

    timed_out: list[str] = []
    crashed: list[str] = []

    # Each PR is run alone against the default branch, so a test that fails only
    # because it needs another PR in the batch is blamed on the PR that runs it.
    def failing(name: str, ref: str) -> set[str]:
        path = add_worktree(name, ref)
        remaining = list(batch)
        while True:
            code, out = step(
                name, [*prefix, "-q", "--", *remaining], path, limits["attribution"]
            )
            # pytest exits 4 on the first id absent at this ref, running nothing;
            # an absent test cannot fail there, so drop it and rerun the rest.
            missing = NOT_FOUND_RE.search(out) if code == 4 else None
            dropped = [i for i in remaining if missing and missing[1].endswith(i)]
            if not dropped:
                break
            remaining = [i for i in remaining if i not in dropped]
            if not remaining:
                return set()
        found = set(_ids(out))
        if code is None:
            timed_out.append(name)
        elif code != 0 and not found:
            crashed.append(name)
        return found

    baseline = failing("baseline", "refs/integration/default")
    per_pr = {}
    for n in order:
        if timed_out or crashed:
            break
        per_pr[n] = failing(f"pr-{n}", heads[n]["headRefOid"])
    if timed_out or crashed:
        reason = "timed out" if timed_out else "pytest failed without test ids"
        report["test"]["note"] = (
            f"attribution skipped: {reason} ({', '.join(timed_out or crashed)})"
        )
        return
    for test in batch:
        if test in baseline:
            entry = {"test": test, "baseline": True}
        else:
            owners = [heads[n]["url"] for n in order if test in per_pr[n]]
            entry = (
                {"test": test, "prs": owners}
                if owners
                else {"test": test, "interaction": True}
            )
        report["test"]["failures"].append(entry)
    report["test"]["failures"] += [
        {"test": t, "not attributed": True} for t in ids[MAX_IDS:]
    ]


def _numbers(text: str) -> list[int]:
    parts = [p for p in text.split(",") if p]
    if not parts or not all(p.isdecimal() and int(p) > 0 for p in parts):
        raise argparse.ArgumentTypeError(f"{text!r} is not a list of PR numbers")
    return [int(p) for p in parts]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="integrate_batch.py")
    parser.add_argument("--default", required=True)
    parser.add_argument("--prs", type=_numbers, required=True)
    args = parser.parse_args(argv)
    if not REF_RE.fullmatch(args.default):
        parser.error(f"invalid --default {args.default!r}")
    signal.signal(signal.SIGTERM, _on_sigterm)
    try:
        report = integrate(args.default, args.prs)
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"integrate_batch.py: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
