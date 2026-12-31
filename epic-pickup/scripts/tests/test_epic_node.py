import builtins
import json
import os
import subprocess

import epic_node
import epic_state
import pytest
from epic_node import (
    baseline,
    capability,
    confirm,
    lock,
    main,
    prepare,
    slugify,
    unlock,
)

R = "o/r"
STATUS = ("git", "status", "--porcelain")
SHOW = ("git", "branch", "--show-current")
LIST = ("gh", "issue", "develop", "576", "--repo", R, "--list")
DEVELOP = ("gh", "issue", "develop", "576", "--repo", R, "--base", "main", "--checkout")
VIEW = ("gh", "issue", "view", "576", "--repo", R, "--json", "title", "-q", ".title")


def named(name: str, base: str = "main") -> tuple[str, ...]:
    return (
        *("gh", "issue", "develop", "576", "--repo", R),
        *("--name", name, "--base", base, "--checkout"),
    )


class FakeShell:
    def __init__(self, responses: dict[tuple[str, ...], str | Exception]):
        self.responses = {STATUS: "", LIST: "", **responses}
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str]) -> str:
        self.calls.append(cmd)
        result = self.responses.get(tuple(cmd), "")
        if isinstance(result, Exception):
            raise result
        return result

    def called(self, *cmd: str) -> bool:
        return list(cmd) in self.calls


def fail() -> RuntimeError:
    return RuntimeError("boom")


def run(shell: FakeShell, base: str = "main"):
    return prepare(576, R, base, shell)


def test_dirty_tree_halts():
    shell = FakeShell({STATUS: " M a.py\n?? b.py\n"})
    result = run(shell)
    assert result == {
        "status": "halt",
        "reason": "dirty-tree",
        "message": "Halt: working tree is not clean (dirty paths: a.py, b.py).",
        "detail": ["a.py", "b.py"],
    }
    assert not any(c[:2] == ["git", "checkout"] for c in shell.calls)


def test_untracked_review_logs_do_not_halt():
    logs = "?? adversarial-plan-review-log/20261230T055137.json\n"
    logs += "?? adversarial-review-log/20261230T055200.json\n"
    assert run(FakeShell({STATUS: logs, SHOW: "576-foo\n"}))["status"] == "ready"


def test_review_log_exemption_is_narrow():
    status = "?? adversarial-review-log/x.json\n M adversarial-review-log/y.json\n"
    status += "?? adversarial-review-log/sub/z.json\n?? adversarial-review-log/n.txt\n"
    assert run(FakeShell({STATUS: status}))["detail"] == [
        "adversarial-review-log/y.json",
        "adversarial-review-log/sub/z.json",
        "adversarial-review-log/n.txt",
    ]


def test_dirty_tree_detail_keeps_leading_space_path_and_rename():
    shell = FakeShell({STATUS: " M a.py\nR  old.py -> new.py\n"})
    assert run(shell)["detail"] == ["a.py", "old.py -> new.py"]


def test_first_node_detaches_at_origin_main():
    shell = FakeShell({SHOW: "576-foo\n"})
    result = run(shell)
    assert shell.called("git", "fetch", "origin", "main")
    assert shell.called("git", "checkout", "--detach", "origin/main")
    assert result == {
        "status": "ready",
        "branch": "576-foo",
        "ticket_base": "origin/main",
        "recreated_from": None,
    }


def test_later_node_checks_out_base():
    shell = FakeShell({SHOW: "576-foo\n"})
    result = run(shell, "575-prev")
    assert shell.called("git", "checkout", "575-prev")
    assert not shell.called("git", "fetch", "origin", "main")
    assert result["ticket_base"] == "575-prev"


def test_existing_valid_linked_branch_reused():
    shell = FakeShell(
        {
            LIST: "576-bad→x\thttps://x\n576-good\thttps://y\n",
            SHOW: "576-good\n",
        }
    )
    result = run(shell)
    assert shell.called("git", "checkout", "576-good")
    assert not any("--checkout" in c for c in shell.calls)
    assert result["branch"] == "576-good"


def test_no_linked_branch_runs_develop_checkout():
    shell = FakeShell({SHOW: "576-foo\n"})
    run(shell)
    assert list(DEVELOP) in shell.calls


def test_develop_list_failure_treated_as_none_linked():
    shell = FakeShell({LIST: fail(), SHOW: "576-foo\n"})
    assert run(shell)["status"] == "ready"
    assert list(DEVELOP) in shell.calls


def test_branch_not_starting_with_ticket_halts():
    result = run(FakeShell({SHOW: "feature-x\n"}))
    assert result["reason"] == "unexpected-branch-name"
    assert result["message"] == (
        "Halt: checked-out branch feature-x does not match the expected "
        "576-<title-slug> convention for node #576."
    )
    assert result["detail"] is None


def test_non_ascii_fresh_branch_recreated_with_slug():
    old = "576-t23-a\u2192b"
    new = "576-t23-add-pic-node"
    shell = FakeShell(
        {
            ("git", "rev-list", "--count", f"origin/main..{old}"): "0\n",
            VIEW: "T23 \u2014 Add \u00c9pic \u2192 Node!\n",
        }
    )
    outputs = iter([old + "\n", new + "\n"])
    real_call = shell.__call__

    def fake(cmd: list[str]) -> str:
        return next(outputs) if tuple(cmd) == SHOW else real_call(cmd)

    result = prepare(576, R, "main", fake)
    assert list(named(new)) in shell.calls
    assert result["recreated_from"] == old
    assert result["branch"] == new
    assert result["ticket_base"] == "origin/main"


def bad_branch_shell(extra: dict[tuple[str, ...], str | Exception]) -> FakeShell:
    old = "576-a→b"
    return FakeShell({SHOW: old + "\n", **extra})


BAD = "576-a→b"
REV = ("git", "rev-list", "--count", f"origin/main..{BAD}")
BAD_COMMITS_MSG = (
    f"Halt: branch {BAD} for node #576 fails the ref-name allowlist "
    "^[A-Za-z0-9_][A-Za-z0-9._/-]*$ but already has commits, so it was not "
    "recreated. Do not rename it — renaming a PR's head branch closes the "
    "PR. Recreate the branch under an ASCII name and open a replacement PR."
)


def test_non_ascii_branch_with_commits_halts_without_rename():
    shell = bad_branch_shell({REV: "2\n"})
    result = run(shell)
    assert result["reason"] == "bad-name-has-commits"
    assert result["message"] == BAD_COMMITS_MSG
    assert not any("--name" in c for c in shell.calls)


def test_rev_list_failure_treated_as_has_commits():
    result = run(bad_branch_shell({REV: fail()}))
    assert result["reason"] == "bad-name-has-commits"
    assert result["message"] == BAD_COMMITS_MSG


def recreate_message(name: str) -> str:
    return (
        f"Halt: could not recreate branch {BAD} for node #576 as {name} "
        f"(gh issue view/develop failed, or {name} already exists or is invalid). "
        f"The working tree may still be on {BAD}; {BAD} stays linked/on the remote "
        '(not deleted). Recover manually: gh issue develop "576" --repo "o/r" '
        '--name "576-<ascii-slug>" --base "main" --checkout. '
        f"Do not rename {BAD} — renaming a PR's head branch closes the PR."
    )


def test_recreate_branch_mismatch_halts():
    shell = bad_branch_shell({REV: "0\n", VIEW: "Foo\n"})
    result = run(shell)
    assert result["reason"] == "recreate-failed"
    assert result["message"] == recreate_message("576-foo")


def test_recreate_view_failure_falls_back_to_node_slug():
    shell = bad_branch_shell({REV: "0\n", VIEW: fail()})
    outputs = iter([BAD + "\n", "576-node\n"])
    real_call = shell.__call__

    def fake(cmd: list[str]) -> str:
        return next(outputs) if tuple(cmd) == SHOW else real_call(cmd)

    result = prepare(576, R, "main", fake)
    assert list(named("576-node")) in shell.calls
    assert result["branch"] == "576-node"


def test_recreate_view_failure_then_develop_failure_halts():
    shell = bad_branch_shell({REV: "0\n", VIEW: fail(), named("576-node"): fail()})
    result = run(shell)
    assert result["reason"] == "recreate-failed"
    assert result["message"] == recreate_message("576-node")
    assert "boom" in result["detail"]


def test_recreate_name_failure_halts():
    shell = bad_branch_shell({REV: "0\n", VIEW: "Foo\n", named("576-foo"): fail()})
    result = run(shell)
    assert result["reason"] == "recreate-failed"
    assert result["message"] == recreate_message("576-foo")
    assert "boom" in result["detail"]


def test_title_without_ascii_alnum_yields_node():
    shell = bad_branch_shell({REV: "0\n", VIEW: "→ — …\n"})
    run(shell)
    assert list(named("576-node")) in shell.calls


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("K", ""),
        ("A" * 60, "a" * 50),
        ("x" * 49 + " y", "x" * 49),
        ("--Hi--", "hi"),
    ],
)
def test_slugify(title: str, expected: str):
    assert slugify(title) == expected


def test_all_calls_are_argv_lists_with_separate_branch_and_base():
    shell = FakeShell({SHOW: "576-foo\n"})
    run(shell, "575-prev")
    assert all(
        isinstance(c, list) and all(isinstance(a, str) for a in c) for c in shell.calls
    )
    assert ["git", "checkout", "575-prev"] in shell.calls
    assert any("575-prev" in c for c in shell.calls)

    shell = bad_branch_shell({REV: "0\n", VIEW: "Foo\n"})
    run(shell)
    assert all(isinstance(c, list) for c in shell.calls)
    rev = [c for c in shell.calls if c[:2] == ["git", "rev-list"]]
    assert rev == [["git", "rev-list", "--count", f"origin/main..{BAD}"]]
    assert all(" " not in a for c in shell.calls for a in c if a.startswith("576-"))


def test_checkout_failed_halts():
    msg = (
        "Halt: could not check out base branch {b} for node #576 "
        "(git checkout/fetch failed)."
    )
    shell = FakeShell({("git", "checkout", "575-prev"): fail()})
    result = run(shell, "575-prev")
    assert result["reason"] == "checkout-failed"
    assert result["message"] == msg.format(b="575-prev")
    assert "boom" in result["detail"]
    assert not any(c[0] == "gh" for c in shell.calls)

    shell = FakeShell({("git", "fetch", "origin", "main"): fail()})
    result = run(shell)
    assert result["reason"] == "checkout-failed"
    assert result["message"] == msg.format(b="main")
    assert not any(c[0] == "gh" for c in shell.calls)

    shell = FakeShell({})
    result = run(shell, "--orphan=x")
    assert result["reason"] == "checkout-failed"
    assert not any(c[0] in ("git", "gh") and c != list(STATUS) for c in shell.calls)


@pytest.mark.parametrize(
    "outcome",
    [
        subprocess.CompletedProcess([], 1, "", "nope"),
        subprocess.TimeoutExpired([], 60),
        OSError("no git"),
    ],
)
def test_default_run_shell_raises_runtime_error(monkeypatch, outcome):
    def fake_run(*args, **kwargs):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(epic_node.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError):
        epic_node._default_run_shell(["git", "status"])


LINKED_MSG = (
    "Halt: branch {p} is already linked to #576 from a prior attempt but could "
    "not be checked out. Verify it targets main; if not, unlink it (gh issue "
    'develop "576" --repo "o/r" --remove-branch "{p}") or delete it, then retry.'
)


def test_linked_branch_checkout_failed_halts():
    shell = FakeShell(
        {LIST: "576-good\turl\n", ("git", "checkout", "576-good"): fail()}
    )
    result = run(shell)
    assert result["reason"] == "linked-branch-checkout-failed"
    assert result["message"] == LINKED_MSG.format(p="576-good")
    assert "boom" in result["detail"]


def test_dash_leading_linked_candidate_not_checked_out():
    shell = FakeShell({LIST: "-evil\turl\n"})
    result = run(shell)
    assert result["reason"] == "linked-branch-checkout-failed"
    assert result["message"] == LINKED_MSG.format(p="-evil")
    assert not shell.called("git", "checkout", "-evil")


def test_develop_failed_halts():
    result = run(FakeShell({DEVELOP: fail()}))
    assert result["reason"] == "develop-failed"
    assert result["message"] == (
        "Halt: could not create/checkout a branch for node #576 off main "
        "(`gh issue develop` failed)."
    )
    assert "boom" in result["detail"]


def test_main_prints_one_json_line_and_exit_code(monkeypatch, capsys):
    argv = ["prepare", "--ticket", "576", "--repo", R, "--base", "main"]
    monkeypatch.setattr(epic_node, "_default_run_shell", FakeShell({SHOW: "576-foo\n"}))
    assert epic_node.main(argv) == 0
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1
    assert json.loads(out)["status"] == "ready"

    monkeypatch.setattr(epic_node, "_default_run_shell", FakeShell({STATUS: " M a\n"}))
    assert epic_node.main(argv) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "dirty-tree"


def test_main_unexpected_exception_prints_internal_error(monkeypatch, capsys):
    monkeypatch.setattr(
        epic_node, "_default_run_shell", FakeShell({STATUS: ValueError("x")})
    )
    argv = ["prepare", "--ticket", "576", "--repo", R, "--base", "main"]
    assert epic_node.main(argv) == 1
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1
    parsed = json.loads(out)
    assert parsed["status"] == "halt"
    assert parsed["reason"] == "internal-error"
    assert parsed["detail"] is None


def test_lock_twice_second_is_held_with_first_timestamp(tmp_path):
    d = str(tmp_path)
    assert lock(d, 553, now="2026-01-01T00:00:00Z") == {"status": "locked"}
    info = (tmp_path / "epic-553.lock" / "info").read_text()
    assert "started=2026-01-01T00:00:00Z" in info
    assert lock(d, 553, now="2026-02-02T00:00:00Z") == {
        "status": "halt",
        "reason": "held",
        "since": "2026-01-01T00:00:00Z",
    }


def test_lock_creates_missing_context_dir(tmp_path):
    assert lock(str(tmp_path / "a" / "b"), 1)["status"] == "locked"


def test_lock_held_without_info_reports_since_none(tmp_path):
    (tmp_path / "epic-553.lock").mkdir()
    assert lock(str(tmp_path), 553) == {
        "status": "halt",
        "reason": "held",
        "since": None,
    }


def test_lock_mkdir_failed(tmp_path):
    f = tmp_path / "file"
    f.write_text("")
    assert lock(str(f), 553) == {"status": "halt", "reason": "mkdir-failed"}


def test_lock_info_write_failure_cleans_up(tmp_path, monkeypatch):
    real_open = builtins.open

    def fake_open(path, *a, **kw):
        if str(path).endswith("info"):
            raise OSError("disk full")
        return real_open(path, *a, **kw)

    monkeypatch.setattr(builtins, "open", fake_open)
    assert lock(str(tmp_path), 553) == {"status": "halt", "reason": "mkdir-failed"}
    assert not (tmp_path / "epic-553.lock").exists()


def test_unlock_missing_lock_exits_zero(tmp_path, capsys):
    d = str(tmp_path)
    assert main(["unlock", "--context-dir", d, "--epic", "553"]) == 0
    lock(d, 553)
    assert unlock(d, 553) == {"status": "unlocked"}
    assert not (tmp_path / "epic-553.lock").exists()


def make_skill(root, version, text):
    f = root / "ticket-pickup" / version / "skills" / "ticket-pickup" / "SKILL.md"
    f.parent.mkdir(parents=True)
    f.write_text(text)
    return str(f)


def skill_glob(root):
    return str(root / "ticket-pickup" / "*" / "skills" / "ticket-pickup" / "SKILL.md")


def test_capability_finds_source_layout_skill(tmp_path):
    import glob

    import epic_runner

    f = tmp_path / "ticket-pickup" / "skills" / "ticket-pickup" / "SKILL.md"
    f.parent.mkdir(parents=True)
    f.write_text("--base <ref>")
    source = str(f)
    assert capability((skill_glob(tmp_path / "nowhere"), source)) == {
        "status": "ok",
        "path": source,
    }
    assert glob.glob(epic_runner._SOURCE_SKILL_GLOB)


def test_capability_picks_highest_version(tmp_path):
    make_skill(tmp_path, "1.9.0", "--base <ref>")
    new = make_skill(tmp_path, "1.10.0", "--base <ref>")
    assert capability(skill_glob(tmp_path)) == {"status": "ok", "path": new}


def test_capability_no_base_flag(tmp_path):
    make_skill(tmp_path, "1.9.0", "--base <ref>")
    new = make_skill(tmp_path, "1.10.0", "nothing")
    assert capability(skill_glob(tmp_path)) == {
        "status": "halt",
        "reason": "no-base-flag",
        "path": new,
    }


def test_capability_not_found(tmp_path):
    assert capability(skill_glob(tmp_path)) == {"status": "halt", "reason": "not-found"}


def runs(tmp_path):
    r = tmp_path / ".context" / "runs"
    r.mkdir(parents=True, exist_ok=True)
    return r


def test_baseline_writes_sorted_matching_dirs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = runs(tmp_path)
    for n in ("20260101T000000Z-ticket-577-2", "20260101T000000Z-ticket-577-1"):
        (r / n).mkdir()
    (r / "20260101T000000Z-ticket-5770-3").mkdir()
    (r / "20260101T000000Z-ticket-577-4").write_text("")
    out = baseline(577)
    assert out["count"] == 2
    lines = open(out["path"]).read().splitlines()
    assert lines == [
        os.path.join(".context/runs", "20260101T000000Z-ticket-577-1"),
        os.path.join(".context/runs", "20260101T000000Z-ticket-577-2"),
    ]


def test_baseline_no_matches_writes_empty_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = baseline(577)
    assert out["count"] == 0
    assert open(out["path"]).read() == ""


URL = "https://github.com/o/r/pull/9"
GOOD = {"phase_state": {"phase6": "success"}, "loop_review": {"outcome": "converged"}}
FIXED = {"status", "reason", "phase6", "loop_outcome", "branch", "pr_url"}


def new_run(tmp_path, name, content):
    d = runs(tmp_path) / name
    d.mkdir()
    if content is not None:
        (d / "run.json").write_text(json.dumps(content))
    return d


def shell(branch="577-foo", url=URL):
    return FakeShell(
        {
            SHOW: branch,
            ("gh", "pr", "view", branch.strip(), "--repo", R)
            + ("--json", "url", "-q", ".url"): url,
        }
    )


def do_confirm(tmp_path, sh):
    (tmp_path / "ctx").mkdir(exist_ok=True)
    (tmp_path / "ctx" / "baseline-577").touch()
    return confirm(
        str(tmp_path / "ctx"), 553, 577, R, sh, runs_dir=str(tmp_path / ".context/runs")
    )


def seed(tmp_path):
    epic_state.init(str(tmp_path / "ctx"), 553, [577])


def test_confirm_ignores_run_dir_in_baseline(tmp_path):
    d = new_run(tmp_path, "20260101T000000Z-ticket-577-1", GOOD)
    (tmp_path / "ctx").mkdir()
    (tmp_path / "ctx" / "baseline-577").write_text(str(d))
    sh = shell()
    assert do_confirm(tmp_path, sh)["reason"] == "no-run-json"
    assert sh.calls == []


def test_confirm_node_failed_echoes_values(tmp_path):
    bad = {
        "phase_state": {"phase6": "success"},
        "loop_review": {"outcome": "cap-reached"},
    }
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", bad)
    out = do_confirm(tmp_path, shell())
    assert out == {
        "status": "halt",
        "reason": "node-failed",
        "phase6": "success",
        "loop_outcome": "cap-reached",
        "branch": None,
        "pr_url": None,
    }


def test_confirm_unexpected_run_json_shapes(tmp_path):
    d = new_run(tmp_path, "20260101T000000Z-ticket-577-1", [])
    assert do_confirm(tmp_path, shell())["reason"] == "no-run-json"
    for shape in ({"phase_state": None}, {"phase_state": []}):
        (d / "run.json").write_text(json.dumps(shape))
        out = do_confirm(tmp_path, shell())
        assert out["reason"] == "node-failed"
        assert set(out) == FIXED


def test_confirm_run_json_not_json(tmp_path):
    d = new_run(tmp_path, "20260101T000000Z-ticket-577-1", None)
    (d / "run.json").write_text("{nope")
    assert do_confirm(tmp_path, shell())["reason"] == "no-run-json"


def test_confirm_run_shell_runtime_error_unresolved(tmp_path):
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", GOOD)
    sh = FakeShell({SHOW: fail()})
    assert do_confirm(tmp_path, sh)["reason"] == "unresolved-branch-or-pr"
    assert not any(c[0] == "gh" for c in sh.calls)
    view = ("gh", "pr", "view", "577-foo", "--repo", R)
    sh = FakeShell({SHOW: "577-foo", view + ("--json", "url", "-q", ".url"): fail()})
    assert do_confirm(tmp_path, sh)["reason"] == "unresolved-branch-or-pr"


@pytest.mark.parametrize("branch", ["-x", "HEAD\n", "", "577-$(touch x)"])
def test_confirm_bad_branch_unresolved_without_gh(tmp_path, branch):
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", GOOD)
    seed(tmp_path)
    sh = FakeShell({SHOW: branch})
    assert do_confirm(tmp_path, sh)["reason"] == "unresolved-branch-or-pr"
    assert not any(c[0] == "gh" for c in sh.calls)
    assert epic_state.load(str(tmp_path / "ctx"), 553)["completed"] == {}


def test_confirm_bad_pr_url_unresolved(tmp_path):
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", GOOD)
    out = do_confirm(tmp_path, shell(url="https://evil.example/pull/1"))
    assert out["reason"] == "unresolved-branch-or-pr"


def test_confirm_happy_path_marks_complete(tmp_path):
    seed(tmp_path)
    old = new_run(tmp_path, "20250101T000000Z-ticket-577-1", GOOD)
    baseline(577, str(tmp_path / "ctx"), str(tmp_path / ".context/runs"))
    assert old.exists()
    new_run(tmp_path, "20260101T000000Z-ticket-577-2", GOOD)
    assert do_confirm(tmp_path, shell()) == {
        "status": "complete",
        "branch": "577-foo",
        "pr_url": URL,
    }
    done = epic_state.load(str(tmp_path / "ctx"), 553)["completed"]["577"]
    assert done == {"branch": "577-foo", "pr_url": URL}


def test_confirm_mark_complete_failed(tmp_path):
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", GOOD)
    out = do_confirm(tmp_path, shell())
    assert out["reason"] == "mark-complete-failed"
    assert set(out) == FIXED


def test_confirm_picks_newest_new_run_dir(tmp_path):
    seed(tmp_path)
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", {"phase_state": {}})
    new_run(tmp_path, "20260102T000000Z-ticket-577-2", GOOD)
    assert do_confirm(tmp_path, shell())["status"] == "complete"


def test_main_rejects_malformed_repo(tmp_path):
    argv = ["confirm", "--context-dir", str(tmp_path), "--epic", "1"]
    with pytest.raises(SystemExit) as exc:
        main(argv + ["--ticket", "2", "--repo=bad"])
    assert exc.value.code == 2


def test_confirm_missing_baseline_halts_without_shell(tmp_path):
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", GOOD)
    sh = shell()
    out = confirm(
        str(tmp_path / "ctx"), 553, 577, R, sh, runs_dir=str(tmp_path / ".context/runs")
    )
    assert out["reason"] == "no-run-json"
    assert sh.calls == []


def test_confirm_rejects_other_tickets_branch(tmp_path):
    seed(tmp_path)
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", GOOD)
    sh = shell("999-foo")
    out = do_confirm(tmp_path, sh)
    assert out["reason"] == "unresolved-branch-or-pr"
    assert not any(c[0] == "gh" for c in sh.calls)
    assert epic_state.load(str(tmp_path / "ctx"), 553)["completed"] == {}


def test_main_unlock_exits_zero_even_if_unlock_raises(monkeypatch, capsys):
    def boom(*a, **k):
        raise OSError("nope")

    monkeypatch.setattr(epic_node, "unlock", boom)
    assert main(["unlock", "--context-dir", "x", "--epic", "1"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "unlocked"}


def test_main_new_subcommands_print_one_json_line(tmp_path, capsys):
    assert main(["capability", "--skill-glob", str(tmp_path / "none*")]) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "not-found"


VARIANT = {"notes": {"variant": "decomposed-no-handoff"}}


def api(path):
    return ("gh", "api", "--paginate", "--slurp", f"repos/{R}/issues/{path}")


def sub(number, state="open"):
    return {"number": number, "title": f"T{number} — x", "state": state}


def split_shell(subs, blocked=None):
    responses = {api("577/sub_issues"): json.dumps([subs])}
    for number, deps in (blocked or {}).items():
        responses[api(f"{number}/dependencies/blocked_by")] = json.dumps(
            [[{"number": d} for d in deps]]
        )
    return FakeShell(responses)


def split_confirm(tmp_path, sh, run=VARIANT):
    seed(tmp_path)
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", run)
    return do_confirm(tmp_path, sh)


def split_pair():
    return split_shell([sub(10), sub(20)], {10: [], 20: []})


def estimate_run(**notes):
    return {"notes": {**VARIANT["notes"], **notes}}


def test_confirm_split_returns_the_plan_estimate(tmp_path):
    run = estimate_run(split_estimate_loc="415", split_threshold="300")
    out = split_confirm(tmp_path, split_pair(), run)
    assert out == {
        "status": "split",
        "sub_issues": [10, 20],
        "estimate_loc": 415,
        "threshold": 300,
    }


def test_confirm_split_zero_estimate_is_kept(tmp_path):
    run = estimate_run(split_estimate_loc="0", split_threshold="300")
    out = split_confirm(tmp_path, split_pair(), run)
    assert out["estimate_loc"] == 0


def test_confirm_split_without_an_estimate_is_unchanged(tmp_path):
    out = split_confirm(tmp_path, split_pair())
    assert out == {"status": "split", "sub_issues": [10, 20]}


@pytest.mark.parametrize(
    "notes",
    [
        {"split_threshold": "300"},
        {"split_estimate_loc": "300"},
        {"split_estimate_loc": "x", "split_threshold": "300"},
        {"split_estimate_loc": "\u00b2", "split_threshold": "300"},
        {"split_estimate_loc": "-1", "split_threshold": "300"},
        {"split_estimate_loc": "True", "split_threshold": "300"},
    ],
)
def test_confirm_split_ignores_a_partial_or_malformed_estimate(tmp_path, notes):
    out = split_confirm(tmp_path, split_pair(), estimate_run(**notes))
    assert out == {"status": "split", "sub_issues": [10, 20]}


def test_confirm_split_orders_sub_issues_by_blocked_by(tmp_path):
    sh = split_shell([sub(30), sub(10), sub(20)], {30: [20], 20: [10], 10: []})
    out = split_confirm(tmp_path, sh)
    assert out == {"status": "split", "sub_issues": [10, 20, 30]}
    assert not sh.called(*SHOW)
    state = epic_state.load(str(tmp_path / "ctx"), 553)
    assert state["order"] == [577] and state["completed"] == {}


def test_confirm_split_skips_closed_sub_issues(tmp_path):
    sh = split_shell([sub(10, "closed"), sub(20), sub(30)], {20: [10], 30: [20]})
    out = split_confirm(tmp_path, sh)
    assert out == {"status": "split", "sub_issues": [20, 30]}
    assert not sh.called(*api("10/dependencies/blocked_by"))


def test_confirm_split_ignores_blockers_outside_the_open_set(tmp_path):
    sh = split_shell([sub(10, "closed"), sub(20)], {20: [10, 999]})
    assert split_confirm(tmp_path, sh)["sub_issues"] == [20]


def test_confirm_split_wins_over_a_converged_run(tmp_path):
    sh = split_shell([sub(10)], {10: []})
    out = split_confirm(tmp_path, sh, {**GOOD, **VARIANT})
    assert out == {"status": "split", "sub_issues": [10]}


@pytest.mark.parametrize("subs", [[], [sub(10, "closed")]])
def test_confirm_split_none_halts(tmp_path, subs):
    out = split_confirm(tmp_path, split_shell(subs))
    assert out["status"] == "halt" and out["reason"] == "split-none"
    assert set(out) == FIXED


@pytest.mark.parametrize(
    "responses",
    [
        {api("577/sub_issues"): fail()},
        {api("577/sub_issues"): "not json"},
        {api("577/sub_issues"): '[[{"number": 10}]]'},
        {
            api("577/sub_issues"): json.dumps([[sub(10)]]),
            api("10/dependencies/blocked_by"): fail(),
        },
        {
            api("577/sub_issues"): json.dumps([[sub(10)]]),
            api("10/dependencies/blocked_by"): "{",
        },
    ],
)
def test_confirm_split_unreadable_halts(tmp_path, responses):
    out = split_confirm(tmp_path, FakeShell(responses))
    assert out["status"] == "halt" and out["reason"] == "split-unreadable"
    assert set(out) == FIXED


def test_confirm_split_dependency_cycle_halts(tmp_path):
    sh = split_shell([sub(10), sub(20)], {10: [20], 20: [10]})
    assert split_confirm(tmp_path, sh)["reason"] == "split-unreadable"


@pytest.mark.parametrize("notes", [{}, {"variant": "plain"}, [], None])
def test_confirm_without_split_variant_is_node_failed(tmp_path, notes):
    sh = split_shell([sub(10)], {10: []})
    out = split_confirm(tmp_path, sh, {"notes": notes, "phase_state": {}})
    assert out["reason"] == "node-failed"
    assert sh.calls == []


B = "576-good"
BEHIND = ("git", "rev-list", "--count", "HEAD..origin/main")
REMOTE_REF = ("git", "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{B}")
OWN = (
    *("git", "rev-list", "--count", B, f"origin/{B}", "--not"),
    *(f"--exclude={B}", "--branches", f"--exclude=origin/{B}", "--remotes"),
)
OWN_LOCAL_ONLY = (
    *("git", "rev-list", "--count", B, "--not"),
    *(f"--exclude={B}", "--branches", "--remotes"),
)
OPEN_PRS = (
    *("gh", "pr", "list", "--repo", R, "--head", B, "--state", "open"),
    *("--json", "number", "-q", "length"),
)
LS_REMOTE = ("git", "ls-remote", "--heads", "origin", f"refs/heads/{B}")
TIP = ("git", "rev-parse", B)
PUSH_DEL = ("git", "push", "origin", "--delete", B)
BRANCH_D = ("git", "branch", "-D", B)


def stale() -> FakeShell:
    return FakeShell(
        {
            LIST: f"{B}\thttps://y\n",
            SHOW: f"{B}\n",
            BEHIND: "3\n",
            OWN: "0\n",
            OPEN_PRS: "0\n",
            LS_REMOTE: f"abc\trefs/heads/{B}\n",
            TIP: "abc123\n",
        }
    )


def shell_with(extra: dict[tuple[str, ...], str | Exception]) -> FakeShell:
    shell = stale()
    shell.responses.update(extra)
    return shell


def called(shell: FakeShell) -> set[tuple[str, ...]]:
    return {tuple(c) for c in shell.calls}


def test_stale_branch_without_own_commits_is_rebuilt():
    shell = stale()
    result = run(shell)
    assert shell.called("git", "checkout", "--detach", "origin/main")
    assert shell.calls.index(list(PUSH_DEL)) < shell.calls.index(list(BRANCH_D))
    assert list(DEVELOP) in shell.calls
    assert result["status"] == "ready"
    assert result["rebuilt"]["tip"] == "abc123"
    assert "abc123" in result["rebuilt"]["restore"]


def test_stale_branch_with_own_commits_is_kept():
    shell = shell_with({OWN: "2\n"})
    result = run(shell)
    assert result["status"] == "ready"
    assert result["branch"] == B
    assert not {BRANCH_D, PUSH_DEL} & called(shell)
    assert "rebuilt" not in result


def test_stale_branch_with_remote_only_commits_is_kept():
    shell = shell_with({OWN: "1\n"})
    assert run(shell)["status"] == "ready"
    assert not {BRANCH_D, PUSH_DEL} & called(shell)


def test_resumed_branch_behind_main_with_own_commits_is_ready():
    shell = shell_with({BEHIND: "5\n", OWN: "3\n"})
    assert run(shell)["status"] == "ready"
    assert BRANCH_D not in called(shell)


def test_stale_branch_with_open_pr_halts():
    shell = shell_with({OPEN_PRS: "1\n"})
    assert run(shell)["reason"] == "stale-branch-has-pr"
    assert not {BRANCH_D, PUSH_DEL} & called(shell)


def test_stale_branch_remote_absent_still_rebuilt():
    shell = shell_with({LS_REMOTE: "", REMOTE_REF: fail(), OWN_LOCAL_ONLY: "0\n"})
    result = run(shell)
    assert PUSH_DEL not in called(shell)
    assert BRANCH_D in called(shell)
    assert result["status"] == "ready"


def test_stale_branch_remote_delete_failure_halts_local_intact():
    shell = shell_with({PUSH_DEL: fail()})
    result = run(shell)
    assert result["reason"] == "stale-branch-delete-failed"
    assert BRANCH_D not in called(shell)
    assert "abc123" in result["detail"]


def test_stale_branch_local_delete_failure_halts():
    result = run(shell_with({BRANCH_D: fail()}))
    assert result["reason"] == "stale-branch-delete-failed"
    assert "abc123" in result["detail"]
    assert "git branch" in result["detail"]


def test_develop_failure_after_rebuild_names_tip():
    result = run(shell_with({DEVELOP: fail()}))
    assert result["reason"] == "develop-failed"
    assert "abc123" in result["message"]
    assert "git push origin" in result["message"]


def test_stale_branch_pr_check_failure_halts_without_delete():
    shell = shell_with({OPEN_PRS: fail()})
    assert run(shell)["reason"] == "stale-branch-has-pr"
    assert not {BRANCH_D, PUSH_DEL} & called(shell)


def test_stale_branch_own_count_failure_keeps_branch():
    shell = shell_with({OWN: fail()})
    assert run(shell)["branch"] == B
    assert not {BRANCH_D, PUSH_DEL} & called(shell)


def test_stale_branch_fetch_failure_with_remote_present_keeps_branch():
    shell = shell_with({("git", "fetch", "origin", B): fail()})
    assert run(shell)["branch"] == B
    assert not {BRANCH_D, PUSH_DEL} & called(shell)


def test_current_branch_not_touched():
    shell = shell_with({BEHIND: "0\n"})
    result = run(shell)
    assert result["branch"] == B
    assert OWN not in called(shell)
    assert BRANCH_D not in called(shell)


def test_stale_check_failure_keeps_branch():
    shell = shell_with({BEHIND: fail()})
    assert run(shell)["branch"] == B
    assert BRANCH_D not in called(shell)


def stopped(outcome, open_blocking=None):
    loop = {"outcome": outcome}
    if open_blocking is not None:
        loop["open_blocking"] = open_blocking
    return {"phase_state": {"phase6": "success"}, "loop_review": loop}


def test_confirm_cap_reached_zero_open_accepts_with_warning(tmp_path):
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", stopped("cap-reached", 0))
    seed(tmp_path)
    out = do_confirm(tmp_path, shell())
    assert out["status"] == "complete"
    assert "re-reviewed" in out["warning"]
    assert "577" in epic_state.load(str(tmp_path / "ctx"), 553)["completed"]


def test_confirm_aborted_zero_open_accepts_with_warning(tmp_path):
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", stopped("aborted", 0))
    seed(tmp_path)
    out = do_confirm(tmp_path, shell())
    assert out["status"] == "complete"
    assert out["warning"] != epic_node._STOP_WARNINGS["cap-reached"]


@pytest.mark.parametrize(
    "run", [stopped("aborted", 2), stopped("other", 0), stopped("cap-reached", True)]
)
def test_confirm_open_or_unknown_outcome_halts(tmp_path, run):
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", run)
    assert do_confirm(tmp_path, shell())["reason"] == "node-failed"


def test_confirm_accepted_without_pr_halts(tmp_path):
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", stopped("cap-reached", 0))
    assert do_confirm(tmp_path, shell(url=""))["reason"] == "unresolved-branch-or-pr"


SIZE = {"size_over": "true", "plan_estimate_loc": "130", "final_diff_loc": "338"}


def test_confirm_records_size_when_over(tmp_path):
    seed(tmp_path)
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", {**GOOD, "notes": SIZE})
    assert do_confirm(tmp_path, shell())["status"] == "complete"
    done = epic_state.load(str(tmp_path / "ctx"), 553)["completed"]["577"]
    assert done["size"] == {"estimate_loc": 130, "diff_loc": 338}


@pytest.mark.parametrize(
    "notes",
    [
        {},
        {**SIZE, "size_over": "false"},
        {k: v for k, v in SIZE.items() if k != "size_over"},
        {**SIZE, "plan_estimate_loc": "x"},
        {**SIZE, "final_diff_loc": "-1"},
        {**SIZE, "plan_estimate_loc": "0"},
        {k: v for k, v in SIZE.items() if k != "final_diff_loc"},
    ],
)
def test_confirm_size_absent_or_malformed_records_none(tmp_path, notes):
    seed(tmp_path)
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", {**GOOD, "notes": notes})
    assert do_confirm(tmp_path, shell())["status"] == "complete"
    done = epic_state.load(str(tmp_path / "ctx"), 553)["completed"]["577"]
    assert "size" not in done


NOPR = {"notes": {"variant": "no-pr"}}
DIFF_OK = ("git", "diff", "--quiet", "origin/main...577-foo")
COUNT = ("git", "rev-list", "--count", "origin/main..577-foo")
NP_TIP = ("git", "rev-parse", "577-foo")
LSREM = ("git", "ls-remote", "--heads", "origin", "refs/heads/577-foo")


def no_pr_shell(over=None):
    base = {
        SHOW: "577-foo",
        COUNT: "0\n",
        NP_TIP: "abc123\n",
        LSREM: "x\trefs/heads/577-foo\n",
        ("git", "rev-list", "--count", "origin/main..origin/577-foo"): "0\n",
    }
    return FakeShell({**base, **(over or {})})


def no_pr_confirm(tmp_path, sh, order=(577, 578), completed=None):
    ctx = str(tmp_path / "ctx")
    epic_state.init(ctx, 553, list(order))
    for t, b in (completed or {}).items():
        epic_state.mark_complete(ctx, 553, t, b, "u")
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", NOPR)
    return do_confirm(tmp_path, sh)


def test_no_pr_first_node_complete_and_cleaned(tmp_path):
    sh = no_pr_shell()
    out = no_pr_confirm(tmp_path, sh)
    assert out == {"status": "complete", "branch": "main", "pr_url": "", "no_pr": True}
    state = epic_state.load(str(tmp_path / "ctx"), 553)
    assert state["completed"]["577"] == {"branch": "main", "pr_url": ""}
    assert epic_state.resume_base(state, 578) == "main"
    assert sh.called("git", "checkout", "--detach", "origin/main")
    assert sh.called("git", "push", "origin", "--delete", "577-foo")
    assert sh.called("git", "branch", "-D", "577-foo")
    pushes = [c for c in sh.calls if c[:2] == ["git", "push"]]
    assert pushes == [["git", "push", "origin", "--delete", "577-foo"]]


def test_no_pr_remote_with_commits_is_left_in_place(tmp_path):
    ahead = ("git", "rev-list", "--count", "origin/main..origin/577-foo")
    sh = no_pr_shell({ahead: "2\n"})
    no_pr_confirm(tmp_path, sh)
    assert not sh.called("git", "push", "origin", "--delete", "577-foo")


def test_no_pr_mid_stack_keeps_base(tmp_path):
    sh = no_pr_shell()
    sh.responses[("git", "rev-list", "--count", "6014-t21-x..577-foo")] = "0"
    sh.responses[("git", "rev-list", "--count", "6014-t21-x..origin/577-foo")] = "0"
    out = no_pr_confirm(tmp_path, sh, order=(1, 577, 578), completed={1: "6014-t21-x"})
    assert out["branch"] == "6014-t21-x"
    assert sh.called("git", "diff", "--quiet", "6014-t21-x...577-foo")
    assert sh.called("git", "push", "origin", "--delete", "577-foo")
    state = epic_state.load(str(tmp_path / "ctx"), 553)
    assert epic_state.resume_base(state, 578) == "6014-t21-x"


def test_no_pr_nonempty_diff_halts(tmp_path):
    sh = no_pr_shell({DIFF_OK: RuntimeError("exit 1")})
    out = no_pr_confirm(tmp_path, sh)
    assert out["reason"] == "node-failed"
    assert not any(
        c[:2] == ["git", "push"] or c[:3] == ["git", "branch", "-D"] for c in sh.calls
    )
    assert not sh.called("git", "checkout", "--detach", "origin/main")
    assert epic_state.load(str(tmp_path / "ctx"), 553)["completed"] == {}


@pytest.mark.parametrize("branch", ["main", "999-foo", "577-a b", "HEAD", ""])
def test_no_pr_bad_branch_unresolved(tmp_path, branch):
    sh = no_pr_shell({SHOW: branch})
    out = no_pr_confirm(tmp_path, sh)
    assert out["reason"] == "unresolved-branch-or-pr"
    assert not any(c[:2] in (["git", "diff"], ["git", "push"]) for c in sh.calls)


def test_no_pr_unresolvable_base_halts(tmp_path):
    sh = no_pr_shell()
    (tmp_path / "ctx").mkdir()
    new_run(tmp_path, "20260101T000000Z-ticket-577-1", NOPR)
    out = do_confirm(tmp_path, sh)
    assert out["reason"] == "node-failed"
    assert not any(c[:2] == ["git", "push"] for c in sh.calls)


def test_no_pr_bad_base_halts(tmp_path):
    sh = no_pr_shell()
    out = no_pr_confirm(tmp_path, sh, order=(1, 577), completed={1: "--force"})
    assert out["reason"] == "node-failed"
    assert "--force" in json.dumps(out)
    assert not any(c[:2] in (["git", "diff"], ["git", "push"]) for c in sh.calls)


def test_no_pr_branch_with_commits_not_deleted(tmp_path):
    sh = no_pr_shell({COUNT: "2\n"})
    out = no_pr_confirm(tmp_path, sh)
    assert out["status"] == "complete"
    assert "577-foo" in out["warning"] and "abc123" in out["warning"]
    assert not any(
        c[:2] == ["git", "push"] or c[:3] == ["git", "branch", "-D"] for c in sh.calls
    )


def test_no_pr_remote_already_gone(tmp_path):
    sh = no_pr_shell({LSREM: ""})
    out = no_pr_confirm(tmp_path, sh)
    assert "warning" not in out
    assert not any(c[:2] == ["git", "push"] for c in sh.calls)
    assert sh.called("git", "branch", "-D", "577-foo")


def test_no_pr_delete_failure_warns_with_tip(tmp_path):
    sh = no_pr_shell(
        {("git", "push", "origin", "--delete", "577-foo"): RuntimeError("denied")}
    )
    out = no_pr_confirm(tmp_path, sh)
    assert out["status"] == "complete"
    assert "abc123" in out["warning"]
    assert "git push origin --delete 577-foo" in out["warning"]
    assert (
        epic_state.load(str(tmp_path / "ctx"), 553)["completed"]["577"]["pr_url"] == ""
    )


def _final(run_dir, rows):
    p = run_dir / "runner"
    p.mkdir(parents=True)
    (p / "acceptance-final.json").write_text(json.dumps({"rows": rows, "overall": "x"}))


def test_not_done_lists_flagged_criteria(tmp_path):
    runs = tmp_path / "runs"
    _final(
        runs / "20260101T000000Z-ticket-7-1",
        [
            {
                "criterion": "posted on epic",
                "status": "Not met",
                "notes": "not done: no URL of the action recorded",
            },
            {"criterion": "ok", "status": "Met", "notes": ""},
            {"criterion": "other", "status": "Not met", "notes": "failed"},
            "junk",
        ],
    )
    assert epic_node.not_done(str(runs), 7) == ["posted on epic"]


def test_not_done_reads_newest_run(tmp_path):
    runs = tmp_path / "runs"
    flagged = {"criterion": "c", "status": "Not met", "notes": "not done: x"}
    _final(runs / "20260101T000000Z-ticket-7-1", [flagged])
    _final(runs / "20260102T000000Z-ticket-7-2", [])
    assert epic_node.not_done(str(runs), 7) == []


def test_not_done_skips_newest_run_without_file(tmp_path):
    runs = tmp_path / "runs"
    _final(
        runs / "20260101T000000Z-ticket-7-1",
        [{"criterion": "c", "status": "Not met", "notes": "not done: x"}],
    )
    (runs / "20260102T000000Z-ticket-7-2").mkdir(parents=True)
    assert epic_node.not_done(str(runs), 7) == ["c"]


def test_not_done_missing_or_bad_file_is_empty(tmp_path):
    runs = tmp_path / "runs"
    assert epic_node.not_done(str(runs), 7) == []
    run = runs / "20260101T000000Z-ticket-7-1"
    run.mkdir(parents=True)
    assert epic_node.not_done(str(runs), 7) == []
    (run / "runner").mkdir()
    (run / "runner" / "acceptance-final.json").write_text("{")
    assert epic_node.not_done(str(runs), 7) == []
