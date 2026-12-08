import json
import subprocess

import epic_node
import pytest
from epic_node import prepare, slugify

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


def test_recreate_view_failure_halts_without_develop():
    shell = bad_branch_shell({REV: "0\n", VIEW: fail()})
    result = run(shell)
    assert result["reason"] == "recreate-failed"
    assert result["message"] == recreate_message("576-?")
    assert not any("--name" in c for c in shell.calls)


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
