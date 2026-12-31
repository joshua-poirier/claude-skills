"""Per-node branch setup for /epic-pickup: verifies a clean tree, checks out
the base, and gets the node onto an allowlisted `<N>-<slug>` branch."""

import argparse
import glob
import json
import os
import re
import shutil
import subprocess  # nosec B404
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, cast

import dag
import epic_state

_ALLOWLIST_TEXT = "^[A-Za-z0-9_][A-Za-z0-9._/-]*$"
ALLOWLIST = re.compile(_ALLOWLIST_TEXT)
_SHELL_TIMEOUT_SECONDS = 60
_Shell = Callable[[list[str]], str]
_PR_URL = re.compile(r"https://github\.com/.+/pull/[0-9]+")
_OK = {"ready", "locked", "unlocked", "ok", "written", "complete"}
_STOP_WARNINGS = {
    "cap-reached": "loop review stopped at the round cap; the last round's "
    "medium+ fixes were committed but not re-reviewed",
    "aborted": "loop review aborted with no medium+ item left open; the last "
    "round was not re-reviewed",
}
_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


def _default_run_shell(cmd: list[str]) -> str:
    try:
        result = subprocess.run(  # nosec B603 B607
            cmd,
            capture_output=True,
            text=True,
            timeout=_SHELL_TIMEOUT_SECONDS,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Command {cmd} timed out after {_SHELL_TIMEOUT_SECONDS}s"
        ) from exc
    except OSError as exc:
        raise RuntimeError(f"Command {cmd} could not be run: {exc}") from exc
    if result.returncode != 0:
        raise RuntimeError(
            f"Command {cmd} failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    return result.stdout


def slugify(title: str) -> str:
    lowered = re.sub(r"[A-Z]", lambda m: m.group().lower(), title)
    slug = re.sub(r"[^a-z0-9]+", "-", lowered).strip("-")
    return slug[:50].rstrip("-")


def _halt(
    reason: str, message: str, detail: str | list[str] | None = None
) -> dict[str, Any]:
    return {"status": "halt", "reason": reason, "message": message, "detail": detail}


def _recreate(
    ticket: int, repo: str, base: str, branch: str, run_shell: _Shell
) -> dict[str, Any]:
    try:
        title = run_shell(
            ["gh", "issue", "view", str(ticket), "--repo", repo]
            + ["--json", "title", "-q", ".title"]
        ).strip()
    except RuntimeError:
        title = ""
    name = f"{ticket}-{slugify(title) or 'node'}"
    detail = None
    try:
        run_shell(
            ["gh", "issue", "develop", str(ticket), "--repo", repo]
            + ["--name", name, "--base", base, "--checkout"]
        )
        ok = (
            ALLOWLIST.fullmatch(name) is not None
            and run_shell(["git", "branch", "--show-current"]).strip() == name
        )
    except RuntimeError as exc:
        ok, detail = False, str(exc)
    if ok:
        return {"name": name}
    return _halt(
        "recreate-failed",
        f"Halt: could not recreate branch {branch} for node #{ticket} as {name} "
        f"(gh issue view/develop failed, or {name} already exists or is invalid). "
        f"The working tree may still be on {branch}; {branch} stays linked/on the "
        f"remote (not deleted). Recover manually: gh issue develop "
        f'"{ticket}" --repo "{repo}" --name "{ticket}-<ascii-slug>" '
        f'--base "{base}" --checkout. Do not rename {branch} — renaming a PR\'s '
        f"head branch closes the PR.",
        detail,
    )


def _count(run_shell: _Shell, cmd: list[str]) -> int | None:
    try:
        out = run_shell(cmd).strip()
    except RuntimeError:
        return None
    return int(out) if out.isdigit() else None


def _rebuild_if_stale(
    picked: str, base_ref: str, repo: str, run_shell: _Shell
) -> dict[str, Any] | None:
    if ALLOWLIST.fullmatch(picked) is None:
        return None
    if _count(run_shell, ["git", "rev-list", "--count", f"HEAD..{base_ref}"]) in (
        None,
        0,
    ):
        return None
    try:
        run_shell(["git", "fetch", "origin", picked])
    except RuntimeError:
        try:
            if run_shell(
                ["git", "ls-remote", "--heads", "origin", f"refs/heads/{picked}"]
            ).strip():
                return None
        except RuntimeError:
            return None
    tips = [picked]
    try:
        run_shell(
            ["git", "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{picked}"]
        )
        tips.append(f"origin/{picked}")
    except RuntimeError:
        pass
    own = _count(
        run_shell,
        ["git", "rev-list", "--count", *tips, "--not"]
        + [f"--exclude={t}" for t in tips[:1]]
        + ["--branches"]
        + [f"--exclude={t}" for t in tips[1:]]
        + ["--remotes"],
    )
    if own != 0:
        return None
    open_prs = _count(
        run_shell,
        ["gh", "pr", "list", "--repo", repo, "--head", picked, "--state", "open"]
        + ["--json", "number", "-q", "length"],
    )
    if open_prs != 0:
        return _halt(
            "stale-branch-has-pr",
            f"Halt: branch {picked} is behind {base_ref} and has an open PR (or the "
            "PR check failed), so it was not deleted; deleting a PR's head branch "
            "closes the PR. Rebase it or close the PR, then retry.",
        )
    try:
        tip = run_shell(["git", "rev-parse", picked]).strip()
    except RuntimeError as exc:
        return _halt(
            "stale-branch-delete-failed",
            f"Halt: could not read the tip of stale branch {picked}.",
            str(exc),
        )
    restore = f"git branch {picked} {tip} && git push origin {tip}:refs/heads/{picked}"
    try:
        run_shell(["git", "checkout", "--detach", base_ref])
        if run_shell(
            ["git", "ls-remote", "--heads", "origin", f"refs/heads/{picked}"]
        ).strip():
            run_shell(["git", "push", "origin", "--delete", picked])
        run_shell(["git", "branch", "-D", picked])
    except RuntimeError as exc:
        return _halt(
            "stale-branch-delete-failed",
            f"Halt: could not delete stale branch {picked}. Tip {tip}; restore "
            f"with: {restore}",
            f"{exc}; tip {tip}; restore: {restore}",
        )
    return {"status": "deleted", "branch": picked, "tip": tip, "restore": restore}


_REVIEW_LOG = re.compile(r"\?\? (adversarial-(plan-)?review-log)/[^/]+\.json")


def prepare(ticket: int, repo: str, base: str, run_shell: _Shell) -> dict[str, Any]:
    porcelain = run_shell(["git", "status", "--porcelain"])
    paths = [
        line[3:]
        for line in porcelain.splitlines()
        if line.strip() and not _REVIEW_LOG.fullmatch(line)
    ]
    if paths:
        return _halt(
            "dirty-tree",
            f"Halt: working tree is not clean (dirty paths: {', '.join(paths)}).",
            paths,
        )

    base_ref = "origin/main" if base == "main" else base
    try:
        if base != "main" and not ALLOWLIST.fullmatch(base):
            raise RuntimeError("base fails the ref-name allowlist")
        if base == "main":
            run_shell(["git", "fetch", "origin", "main"])
            run_shell(["git", "checkout", "--detach", "origin/main"])
        else:
            run_shell(["git", "checkout", base])
    except RuntimeError as exc:
        return _halt(
            "checkout-failed",
            f"Halt: could not check out base branch {base} for node #{ticket} "
            "(git checkout/fetch failed).",
            str(exc),
        )

    try:
        listing = run_shell(
            ["gh", "issue", "develop", str(ticket), "--repo", repo, "--list"]
        )
    except RuntimeError:
        listing = ""
    candidates = [line.split("\t")[0] for line in listing.splitlines() if line.strip()]
    picked = next((c for c in candidates if ALLOWLIST.fullmatch(c)), None)
    if picked is None and candidates:
        picked = candidates[0]

    rebuilt = None
    if picked is not None:
        try:
            if picked.startswith("-"):
                raise RuntimeError("option-like branch name")
            run_shell(["git", "checkout", picked])
        except RuntimeError as exc:
            return _halt(
                "linked-branch-checkout-failed",
                f"Halt: branch {picked} is already linked to #{ticket} from a "
                f"prior attempt but could not be checked out. Verify it targets "
                f'{base}; if not, unlink it (gh issue develop "{ticket}" '
                f'--repo "{repo}" --remove-branch "{picked}") or delete it, '
                f"then retry.",
                str(exc),
            )
        rebuilt = _rebuild_if_stale(picked, base_ref, repo, run_shell)
        if rebuilt is not None and rebuilt["status"] == "halt":
            return rebuilt
        if rebuilt is not None:
            picked = None
    if picked is None:
        try:
            run_shell(
                ["gh", "issue", "develop", str(ticket), "--repo", repo]
                + ["--base", base, "--checkout"]
            )
        except RuntimeError as exc:
            note = (
                f" Deleted stale branch tip {rebuilt['tip']}; restore with: "
                f"{rebuilt['restore']}"
                if rebuilt
                else ""
            )
            return _halt(
                "develop-failed",
                f"Halt: could not create/checkout a branch for node #{ticket} "
                f"off {base} (`gh issue develop` failed).{note}",
                str(exc),
            )

    branch = run_shell(["git", "branch", "--show-current"]).strip()
    if not branch.startswith(f"{ticket}-"):
        return _halt(
            "unexpected-branch-name",
            f"Halt: checked-out branch {branch} does not match the expected "
            f"{ticket}-<title-slug> convention for node #{ticket}.",
        )

    recreated_from = None
    if not ALLOWLIST.fullmatch(branch):
        try:
            ahead = run_shell(
                ["git", "rev-list", "--count", f"{base_ref}..{branch}"]
            ).strip()
        except RuntimeError:
            ahead = ""
        if ahead != "0":
            return _halt(
                "bad-name-has-commits",
                f"Halt: branch {branch} for node #{ticket} fails the ref-name "
                f"allowlist {_ALLOWLIST_TEXT} but already has commits, so it was "
                f"not recreated. Do not rename it — renaming a PR's head branch "
                f"closes the PR. Recreate the branch under an ASCII name and "
                f"open a replacement PR.",
            )
        recreated = _recreate(ticket, repo, base, branch, run_shell)
        if recreated.get("status") == "halt":
            return recreated
        recreated_from, branch = branch, recreated["name"]

    result = {
        "status": "ready",
        "branch": branch,
        "ticket_base": base_ref,
        "recreated_from": recreated_from,
    }
    if rebuilt:
        result["rebuilt"] = rebuilt
    return result


def _lock_dir(context_dir: str, epic: int) -> str:
    return os.path.join(context_dir, f"epic-{epic}.lock")


def lock(context_dir: str, epic: int, now: str | None = None) -> dict[str, Any]:
    path = _lock_dir(context_dir, epic)
    stamp = now or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        os.makedirs(context_dir, exist_ok=True)
    except OSError:
        return {"status": "halt", "reason": "mkdir-failed"}
    try:
        os.mkdir(path)
    except FileExistsError:
        since = None
        try:
            with open(os.path.join(path, "info")) as fh:
                for line in fh.read().splitlines():
                    if line.startswith("started="):
                        since = line[len("started=") :]
        except OSError:
            pass
        return {"status": "halt", "reason": "held", "since": since}
    except OSError:
        return {"status": "halt", "reason": "mkdir-failed"}
    try:
        with open(os.path.join(path, "info"), "w") as fh:
            fh.write(f"pid={os.getpid()}\nstarted={stamp}\n")
    except OSError:
        shutil.rmtree(path, ignore_errors=True)
        return {"status": "halt", "reason": "mkdir-failed"}
    return {"status": "locked"}


def unlock(context_dir: str, epic: int) -> dict[str, Any]:
    shutil.rmtree(_lock_dir(context_dir, epic), ignore_errors=True)
    return {"status": "unlocked"}


def _natural_key(path: str) -> list[Any]:
    return [int(t) if i % 2 else t for i, t in enumerate(re.split(r"(\d+)", path))]


def capability(skill_glob: str | tuple[str, ...]) -> dict[str, Any]:
    patterns = (skill_glob,) if isinstance(skill_glob, str) else skill_glob
    matches = [m for pat in patterns for m in glob.glob(pat)]
    if not matches:
        return {"status": "halt", "reason": "not-found"}
    path = max(matches, key=_natural_key)
    try:
        with open(path) as fh:
            has_flag = "--base <ref>" in fh.read()
    except (OSError, UnicodeDecodeError):
        has_flag = False
    if not has_flag:
        return {"status": "halt", "reason": "no-base-flag", "path": path}
    return {"status": "ok", "path": path}


def _run_dirs(runs_dir: str, ticket: int) -> list[str]:
    pattern = os.path.join(glob.escape(runs_dir), f"*-ticket-{ticket}-*")
    return sorted(d for d in glob.glob(pattern) if os.path.isdir(d))


def not_done(runs_dir: str, ticket: int) -> list[str]:
    data: Any = None
    for d in reversed(_run_dirs(runs_dir, ticket)):
        try:
            with open(os.path.join(d, "runner", "acceptance-final.json")) as fh:
                data = json.load(fh)
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return []
        break
    rows: Any = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    out: list[str] = []
    for r in cast("list[Any]", rows):
        if (
            isinstance(r, dict)
            and r.get("status") == "Not met"
            and isinstance(c := r.get("criterion"), str)
            and isinstance(n := r.get("notes"), str)
            and n.startswith("not done:")
        ):
            out.append(c)
    return out


def baseline(
    ticket: int,
    context_dir: str = ".context/epic-pickup",
    runs_dir: str = ".context/runs",
) -> dict[str, Any]:
    dirs = _run_dirs(runs_dir, ticket)
    os.makedirs(context_dir, exist_ok=True)
    path = os.path.join(context_dir, f"baseline-{ticket}")
    with open(path, "w") as fh:
        fh.write("\n".join(dirs))
    return {"status": "written", "path": path, "count": len(dirs)}


def _confirm_halt(reason: str, **values: Any) -> dict[str, Any]:
    keys = ("phase6", "loop_outcome", "branch", "pr_url")
    return {"status": "halt", "reason": reason, **{k: values.get(k) for k in keys}}


def _field(parent: Any, key: str) -> Any:
    return parent.get(key) if isinstance(parent, dict) else None


def _note_int(notes: Any, key: str) -> int | None:
    value = _field(notes, key)
    if not isinstance(value, str | int) or isinstance(value, bool):
        return None
    try:
        n = int(value)
    except ValueError:
        return None
    return n if n >= 0 else None


def _split_children(ticket: int, repo: str, run_shell: _Shell) -> list[int]:
    open_subs = [
        s
        for s in dag.fetch_sub_issues(ticket, repo, run_shell)
        if s["state"] != "closed"
    ]
    children = dag.children_from_sub_issues(open_subs)
    edges = {
        c.number: dag.fetch_blocked_by(c.number, repo, run_shell) for c in children
    }
    graph = dag.DagResult(
        edges=edges,
        wave=dict.fromkeys(edges, 0),
        position={c.number: c.position for c in children},
    )
    return dag.topo_order(graph)


def _cleanup_no_pr(branch: str, base_ref: str, run_shell: _Shell) -> str | None:
    tip = "unknown"
    try:
        tip = run_shell(["git", "rev-parse", branch]).strip()
        if (
            run_shell(["git", "rev-list", "--count", f"{base_ref}..{branch}"]).strip()
            != "0"
        ):
            return f"branch {branch} (tip {tip}) has commits but no diff; left in place"
        run_shell(["git", "checkout", "--detach", base_ref])
    except RuntimeError as exc:
        return f"could not clean up branch {branch} (tip {tip}): {exc}"
    problems = []
    try:
        if run_shell(
            ["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"]
        ).strip():
            run_shell(["git", "fetch", "origin", branch])
            ahead = run_shell(
                ["git", "rev-list", "--count", f"{base_ref}..origin/{branch}"]
            ).strip()
            if ahead != "0":
                return (
                    f"branch {branch} (tip {tip}): origin/{branch} has commits"
                    " but no diff; local and remote branches left in place"
                )
            run_shell(["git", "push", "origin", "--delete", branch])
    except RuntimeError as exc:
        problems.append(
            f"remote delete failed ({exc}); run: git push origin --delete {branch}"
        )
    try:
        run_shell(["git", "branch", "-D", branch])
    except RuntimeError as exc:
        problems.append(f"local delete failed ({exc})")
    if not problems:
        return None
    return f"branch {branch} (tip {tip}): " + "; ".join(problems)


def _confirm_no_pr(
    context_dir: str, epic: int, ticket: int, run_shell: _Shell
) -> dict[str, Any]:
    branch = ""
    try:
        branch = run_shell(["git", "branch", "--show-current"]).strip()
    except RuntimeError:
        pass
    if not (
        branch != "HEAD"
        and branch.startswith(f"{ticket}-")
        and ALLOWLIST.fullmatch(branch)
    ):
        return _confirm_halt("unresolved-branch-or-pr", branch=branch)

    base = None
    try:
        state = epic_state.load(context_dir, epic)
        if state is not None:
            base = epic_state.resume_base(state, ticket)
    except (RuntimeError, ValueError, KeyError, TypeError):
        pass
    if not isinstance(base, str) or (base != "main" and not ALLOWLIST.fullmatch(base)):
        return {**_confirm_halt("node-failed", branch=branch), "base": base}
    base_ref = "origin/main" if base == "main" else base

    try:
        run_shell(["git", "diff", "--quiet", f"{base_ref}...{branch}"])
    except RuntimeError:
        return {**_confirm_halt("node-failed", branch=branch), "base": base}

    try:
        epic_state.mark_complete(context_dir, epic, ticket, base, "")
    except Exception:  # noqa: BLE001
        return _confirm_halt("mark-complete-failed", branch=branch)

    done = {"status": "complete", "branch": base, "pr_url": "", "no_pr": True}
    warning = _cleanup_no_pr(branch, base_ref, run_shell)
    return {**done, "warning": warning} if warning else done


def confirm(
    context_dir: str,
    epic: int,
    ticket: int,
    repo: str,
    run_shell: _Shell,
    runs_dir: str = ".context/runs",
) -> dict[str, Any]:
    try:
        with open(os.path.join(context_dir, f"baseline-{ticket}")) as fh:
            seen = {line for line in fh.read().splitlines() if line}
    except OSError:
        return _confirm_halt("no-run-json")
    fresh = sorted(
        (d for d in _run_dirs(runs_dir, ticket) if d not in seen), reverse=True
    )
    run: Any = None
    if fresh:
        try:
            with open(os.path.join(fresh[0], "run.json")) as fh:
                run = json.load(fh)
        except (OSError, ValueError):
            run = None
    if not isinstance(run, dict):
        return _confirm_halt("no-run-json")

    if _field(run.get("notes"), "variant") == "decomposed-no-handoff":
        try:
            subs = _split_children(ticket, repo, run_shell)
        except (RuntimeError, ValueError, LookupError, TypeError, dag.CycleError):
            return _confirm_halt("split-unreadable")
        if not subs:
            return _confirm_halt("split-none")
        notes = run.get("notes")
        est = _note_int(notes, "split_estimate_loc")
        limit = _note_int(notes, "split_threshold")
        if est is None or limit is None:
            return {"status": "split", "sub_issues": subs}
        return {
            "status": "split",
            "sub_issues": subs,
            "estimate_loc": est,
            "threshold": limit,
        }

    if _field(run.get("notes"), "variant") == "no-pr":
        return _confirm_no_pr(context_dir, epic, ticket, run_shell)

    phase6 = _field(run.get("phase_state"), "phase6")
    outcome = _field(run.get("loop_review"), "outcome")
    open_blocking = _field(run.get("loop_review"), "open_blocking")
    warning = None
    if phase6 == "success" and outcome != "converged":
        if type(open_blocking) is int and open_blocking == 0:
            warning = _STOP_WARNINGS.get(outcome)
    if not (phase6 == "success" and (outcome == "converged" or warning)):
        return _confirm_halt("node-failed", phase6=phase6, loop_outcome=outcome)
    seen_values = {"phase6": phase6, "loop_outcome": outcome}

    branch = pr_url = ""
    try:
        branch = run_shell(["git", "branch", "--show-current"]).strip()
        if (
            branch != "HEAD"
            and branch.startswith(f"{ticket}-")
            and ALLOWLIST.fullmatch(branch)
        ):
            pr_url = run_shell(
                ["gh", "pr", "view", branch, "--repo", repo]
                + ["--json", "url", "-q", ".url"]
            ).strip()
    except RuntimeError:
        pass
    if not _PR_URL.fullmatch(pr_url):
        return _confirm_halt(
            "unresolved-branch-or-pr", **seen_values, branch=branch, pr_url=pr_url
        )

    notes = run.get("notes")
    est = _note_int(notes, "plan_estimate_loc")
    diff = _note_int(notes, "final_diff_loc")
    size = (
        {"estimate_loc": est, "diff_loc": diff}
        if _field(notes, "size_over") == "true" and est and diff is not None
        else None
    )
    try:
        epic_state.mark_complete(context_dir, epic, ticket, branch, pr_url, size=size)
    except Exception:  # noqa: BLE001
        return _confirm_halt(
            "mark-complete-failed", **seen_values, branch=branch, pr_url=pr_url
        )
    done = {"status": "complete", "branch": branch, "pr_url": pr_url}
    return {**done, "warning": warning} if warning else done


def _repo_arg(value: str) -> str:
    if not _REPO.fullmatch(value):
        raise argparse.ArgumentTypeError(f"invalid repo: {value!r}")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="epic_node")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--ticket", required=True, type=int)
    p.add_argument("--repo", required=True)
    p.add_argument("--base", required=True)
    for name in ("lock", "unlock", "confirm"):
        q = sub.add_parser(name)
        q.add_argument("--context-dir", required=True)
        q.add_argument("--epic", required=True, type=int)
        if name == "confirm":
            q.add_argument("--ticket", required=True, type=int)
            q.add_argument("--repo", required=True, type=_repo_arg)
    q = sub.add_parser("capability")
    q.add_argument("--skill-glob", required=True)
    q = sub.add_parser("baseline")
    q.add_argument("--ticket", required=True, type=int)
    q.add_argument("--context-dir", default=".context/epic-pickup")
    args = parser.parse_args(argv)

    try:
        if args.command == "prepare":
            result = prepare(args.ticket, args.repo, args.base, _default_run_shell)
        elif args.command == "lock":
            result = lock(args.context_dir, args.epic)
        elif args.command == "unlock":
            result = unlock(args.context_dir, args.epic)
        elif args.command == "capability":
            result = capability(args.skill_glob)
        elif args.command == "baseline":
            result = baseline(args.ticket, args.context_dir)
        else:
            result = confirm(
                args.context_dir,
                args.epic,
                args.ticket,
                args.repo,
                _default_run_shell,
            )
    except Exception as exc:  # noqa: BLE001 — never-crash backstop
        result = _halt("internal-error", f"{type(exc).__name__}: {exc}")
        if args.command == "unlock":
            result = {"status": "unlocked"}
    print(json.dumps(result))
    return 0 if result["status"] in _OK else 1


if __name__ == "__main__":
    sys.exit(main())
