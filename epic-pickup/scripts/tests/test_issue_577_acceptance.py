"""Acceptance tests for #577 (epic_node.py lock/capability/confirm)."""

import json

import epic_node
import epic_state
import pytest

REPO = "o/r"
URL = "https://github.com/o/r/pull/9"
GOOD = {"phase_state": {"phase6": "success"}, "loop_review": {"outcome": "converged"}}


def make_shell(branch, calls):
    def shell(cmd):
        calls.append(list(cmd))
        if cmd == ["git", "branch", "--show-current"]:
            return branch
        return URL

    return shell


def add_run(tmp_path, name, content):
    d = tmp_path / "runs" / name
    d.mkdir(parents=True)
    (d / "run.json").write_text(json.dumps(content))
    return d


def do_confirm(tmp_path, shell):
    return epic_node.confirm(
        str(tmp_path / "ctx"), 553, 577, REPO, shell, runs_dir=str(tmp_path / "runs")
    )


def seed(tmp_path, baseline_lines=""):
    ctx = tmp_path / "ctx"
    ctx.mkdir()
    (ctx / "baseline-577").write_text(baseline_lines)
    epic_state.init(str(ctx), 553, [577])


def test_lock_twice_is_held_with_first_timestamp(tmp_path):
    """covers `lock` twice in a row (second is `held` with the first's timestamp)"""
    ctx = str(tmp_path)
    assert epic_node.lock(ctx, 553, now="2026-01-01T00:00:00Z")["status"] == "locked"
    second = epic_node.lock(ctx, 553, now="2030-01-01T00:00:00Z")
    assert second["status"] == "halt"
    assert second["reason"] == "held"
    assert second["since"] == "2026-01-01T00:00:00Z"


def test_unlock_missing_lock_exits_zero(tmp_path, capsys):
    """covers `unlock` on a missing lock (exit 0)"""
    code = epic_node.main(
        ["unlock", "--context-dir", str(tmp_path / "none"), "--epic", "553"]
    )
    assert code == 0
    assert json.loads(capsys.readouterr().out)["status"] == "unlocked"


def skill(tmp_path, version, text):
    f = tmp_path / "tp" / version / "SKILL.md"
    f.parent.mkdir(parents=True)
    f.write_text(text)
    return str(f)


def test_capability_picks_highest_version(tmp_path):
    """two cached versions 1.9.0 and 1.10.0 -> picks 1.10.0"""
    skill(tmp_path, "1.9.0", "--base <ref>")
    new = skill(tmp_path, "1.10.0", "--base <ref>")
    out = epic_node.capability(str(tmp_path / "tp" / "*" / "SKILL.md"))
    assert out == {"status": "ok", "path": new}


def test_capability_no_base_flag(tmp_path):
    """file without `--base <ref>` -> `no-base-flag`"""
    skill(tmp_path, "1.0.0", "nothing here")
    out = epic_node.capability(str(tmp_path / "tp" / "*" / "SKILL.md"))
    assert out["status"] == "halt"
    assert out["reason"] == "no-base-flag"


def test_capability_not_found(tmp_path):
    """no match -> `not-found`"""
    out = epic_node.capability(str(tmp_path / "tp" / "*" / "SKILL.md"))
    assert out["status"] == "halt"
    assert out["reason"] == "not-found"


def test_confirm_ignores_run_dir_in_baseline(tmp_path):
    """a run dir already in the baseline is ignored (`no-run-json`)"""
    d = add_run(tmp_path, "20260101T000000Z-ticket-577-1", GOOD)
    seed(tmp_path, str(d))
    out = do_confirm(tmp_path, make_shell("577-foo", []))
    assert out["status"] == "halt"
    assert out["reason"] == "no-run-json"


def test_confirm_node_failed_echoes_both_values(tmp_path):
    """`phase6: success` + `loop_outcome: cap-reached` -> `node-failed`"""
    bad = {
        "phase_state": {"phase6": "success"},
        "loop_review": {"outcome": "cap-reached"},
    }
    add_run(tmp_path, "20260101T000000Z-ticket-577-1", bad)
    seed(tmp_path)
    out = do_confirm(tmp_path, make_shell("577-foo", []))
    assert out["reason"] == "node-failed"
    assert out["phase6"] == "success"
    assert out["loop_outcome"] == "cap-reached"


@pytest.mark.parametrize("head", ["", "HEAD"])
def test_confirm_detached_head_is_unresolved(tmp_path, head):
    """detached `HEAD` -> `unresolved-branch-or-pr`"""
    add_run(tmp_path, "20260101T000000Z-ticket-577-1", GOOD)
    seed(tmp_path)
    out = do_confirm(tmp_path, make_shell(head, []))
    assert out["status"] == "halt"
    assert out["reason"] == "unresolved-branch-or-pr"


def test_confirm_happy_path_marks_complete_with_branch_and_url(tmp_path):
    """happy path calls mark-complete with the branch and URL"""
    add_run(tmp_path, "20260101T000000Z-ticket-577-1", GOOD)
    seed(tmp_path)
    out = do_confirm(tmp_path, make_shell("577-foo", []))
    assert out == {"status": "complete", "branch": "577-foo", "pr_url": URL}
    done = epic_state.load(str(tmp_path / "ctx"), 553)["completed"]["577"]
    assert done == {"branch": "577-foo", "pr_url": URL}


def test_confirm_rejects_command_substitution_branch_before_state_write(tmp_path):
    """a branch name containing `$(` is rejected before any state write"""
    add_run(tmp_path, "20260101T000000Z-ticket-577-1", GOOD)
    seed(tmp_path)
    calls = []
    out = do_confirm(tmp_path, make_shell("577-$(touch x)", calls))
    assert out["reason"] == "unresolved-branch-or-pr"
    assert not any(c[0] == "gh" for c in calls)
    assert epic_state.load(str(tmp_path / "ctx"), 553)["completed"] == {}
