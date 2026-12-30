"""Acceptance tests for #830 (stale branch rebuild, aborted loop review)."""

import json

import epic_node
import epic_state

REPO = "o/r"
BRANCH = "576-good"
URL = "https://github.com/o/r/pull/9"
OWN = (
    *("git", "rev-list", "--count", BRANCH, f"origin/{BRANCH}", "--not"),
    *(f"--exclude={BRANCH}", "--branches", f"--exclude=origin/{BRANCH}"),
    "--remotes",
)
PUSH_DEL = ("git", "push", "origin", "--delete", BRANCH)
BRANCH_D = ("git", "branch", "-D", BRANCH)


def stale_shell(own="0\n"):
    calls = []
    responses = {
        ("git", "status", "--porcelain"): "",
        ("gh", "issue", "develop", "576", "--repo", REPO, "--list"): (
            f"{BRANCH}\thttps://y\n"
        ),
        ("git", "branch", "--show-current"): f"{BRANCH}\n",
        ("git", "rev-list", "--count", "HEAD..origin/main"): "3\n",
        OWN: own,
        (
            *("gh", "pr", "list", "--repo", REPO, "--head", BRANCH),
            *("--state", "open", "--json", "number", "-q", "length"),
        ): "0\n",
        ("git", "ls-remote", "--heads", "origin", f"refs/heads/{BRANCH}"): (
            f"abc\trefs/heads/{BRANCH}\n"
        ),
        ("git", "rev-parse", BRANCH): "abc123\n",
    }

    def shell(cmd):
        calls.append(tuple(cmd))
        return responses.get(tuple(cmd), "")

    return shell, calls


def test_ac2_stale_branch_without_own_commits_is_deleted_and_rebuilt():
    shell, calls = stale_shell()
    out = epic_node.prepare(576, REPO, "main", shell)
    assert out["status"] == "ready"
    assert PUSH_DEL in calls and BRANCH_D in calls
    assert calls.index(PUSH_DEL) < calls.index(BRANCH_D)


def test_ac2_stale_branch_with_own_commits_is_kept():
    shell, calls = stale_shell(own="2\n")
    out = epic_node.prepare(576, REPO, "main", shell)
    assert out["branch"] == BRANCH
    assert PUSH_DEL not in calls and BRANCH_D not in calls


def confirm_with(tmp_path, loop):
    runs = tmp_path / "runs"
    run_dir = runs / "20260101T000000Z-ticket-577-1"
    run_dir.mkdir(parents=True)
    run = {"phase_state": {"phase6": "success"}, "loop_review": loop}
    (run_dir / "run.json").write_text(json.dumps(run))
    ctx = tmp_path / "ctx"
    ctx.mkdir()
    (ctx / "baseline-577").touch()
    epic_state.init(str(ctx), 553, [577])

    def shell(cmd):
        if cmd == ["git", "branch", "--show-current"]:
            return "577-foo"
        return URL

    return epic_node.confirm(str(ctx), 553, 577, REPO, shell, runs_dir=str(runs))


def test_ac3_aborted_loop_review_with_no_blocking_items_completes(tmp_path):
    out = confirm_with(tmp_path, {"outcome": "aborted", "open_blocking": 0})
    assert out["status"] == "complete"
    assert out["warning"]


def test_ac3_aborted_loop_review_with_blocking_items_halts(tmp_path):
    out = confirm_with(tmp_path, {"outcome": "aborted", "open_blocking": 2})
    assert out["status"] == "halt"
    assert out["reason"] == "node-failed"
