"""Guard for issue #498: the ref-name allowlist is applied right after a node's
branch is created, not only before ``mark-complete``.

``gh issue develop`` derives the branch name from the issue title, so a
non-ASCII title (e.g. ``→``) passes the ``<N>-*`` prefix check but fails the
allowlist. Caught only before ``mark-complete``, the node has already run and
opened its PR, and renaming the head branch then closes that PR. The guard now
lives in ``epic_node.prepare``, which recreates the branch under an ASCII slug
or halts. ``epic_node.confirm`` keeps the allowlist as a late backstop.

The static tests pin that ordering in SKILL.md; the rest drive ``epic_node``
directly, with a fake ``run_shell`` or a temp git repo and a stubbed ``gh``.
"""

import os
import pathlib
import subprocess

import epic_node
import pytest

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent / "skills" / "epic-pickup" / "SKILL.md"
).read_text()

BAD = "455-kill-→-x"


class FakeShell:
    def __init__(
        self,
        listing: list[str],
        title: str = "Kill x",
        rev_list: str | None = "0",
    ) -> None:
        self.listing = listing
        self.title = title
        self.rev_list = rev_list
        self.current = "prev"
        self.checkouts: list[str] = []
        self.created: list[str] = []

    def __call__(self, cmd: list[str]) -> str:
        if cmd[:2] == ["git", "status"]:
            return ""
        if cmd[:2] == ["git", "branch"]:
            return self.current + "\n"
        if cmd[:2] == ["git", "rev-list"]:
            if self.rev_list is None:
                raise RuntimeError("no base ref")
            return self.rev_list
        if cmd[:2] == ["git", "checkout"]:
            self.current = cmd[2]
            self.checkouts.append(cmd[2])
            return ""
        if cmd[:3] == ["gh", "issue", "view"]:
            return self.title
        if cmd[:3] == ["gh", "issue", "develop"]:
            if "--list" in cmd:
                return "".join(f"{b}\tx\n" for b in self.listing)
            if "--name" in cmd:
                self.current = cmd[cmd.index("--name") + 1]
            else:
                self.current = "455-created"
            self.created.append(self.current)
            return ""
        raise AssertionError(cmd)


def test_allowlist_runs_before_ticket_pickup_and_stays_as_late_backstop() -> None:
    step5 = SKILL_MD.index("## Step 5 — Loop over remaining nodes")
    prepare_idx = SKILL_MD.index("epic_node.py prepare", step5)
    invoke_idx = SKILL_MD.index("Skill: ticket-pickup:ticket-pickup", step5)
    assert prepare_idx < invoke_idx
    assert "ref-name allowlist" in SKILL_MD[prepare_idx:invoke_idx]
    assert "unresolved-branch-or-pr" in SKILL_MD[invoke_idx:]


def test_confirm_rejects_non_allowlisted_branch(tmp_path) -> None:
    runs = tmp_path / "runs" / "t-ticket-455-a"
    runs.mkdir(parents=True)
    (runs / "run.json").write_text(
        '{"phase_state": {"phase6": "success"},'
        ' "loop_review": {"outcome": "converged"}}'
    )
    ctx = tmp_path / "ctx"
    ctx.mkdir()
    (ctx / "baseline-455").write_text("")
    shell = FakeShell([])
    shell.current = BAD
    out = epic_node.confirm(
        str(ctx), 9, 455, "o/r", shell, runs_dir=str(tmp_path / "runs")
    )
    assert out["reason"] == "unresolved-branch-or-pr"


def test_halt_message_says_renaming_closes_the_pr() -> None:
    shell = FakeShell([BAD], rev_list="3")
    out = epic_node.prepare(455, "o/r", "prev", shell)
    assert out["reason"] == "bad-name-has-commits"
    assert "renaming a PR's head branch closes the PR" in out["message"]


def test_slug_of_non_ascii_title_is_allowlist_valid() -> None:
    title = "E2.6h — Kill table during upload: audit the run → finish window …"
    slug = epic_node.slugify(title)
    assert slug == "e2-6h-kill-table-during-upload-audit-the-run-finish-window"[
        :50
    ].rstrip("-")
    assert epic_node.ALLOWLIST.match(f"455-{slug}")


def test_slug_falls_back_when_title_has_no_ascii_alphanumerics() -> None:
    assert epic_node.slugify("→→→ …") == ""
    assert epic_node.slugify("") == ""
    shell = FakeShell([BAD], title="→→→ …")
    out = epic_node.prepare(455, "o/r", "prev", shell)
    assert out["branch"] == "455-node"


def test_slug_truncates_without_trailing_hyphen() -> None:
    slug = epic_node.slugify("word " * 30)
    assert len(slug) <= 50
    assert not slug.endswith("-") and not slug.startswith("-")


def test_pick_prefers_first_allowlisted_branch() -> None:
    shell = FakeShell(["455-kill-→-x", "455-kill-x", "455-other"])
    out = epic_node.prepare(455, "o/r", "prev", shell)
    assert shell.checkouts == ["prev", "455-kill-x"]
    assert out["branch"] == "455-kill-x" and out["recreated_from"] is None


def test_pick_falls_back_to_first_when_none_valid() -> None:
    shell = FakeShell(["455-a→", "455-b→"])
    epic_node.prepare(455, "o/r", "prev", shell)
    assert shell.checkouts[:2] == ["prev", "455-a→"]


def test_pick_with_empty_list_creates_the_branch() -> None:
    shell = FakeShell([])
    out = epic_node.prepare(455, "o/r", "prev", shell)
    assert shell.created == ["455-created"] and out["branch"] == "455-created"


def test_halts_when_commit_count_cannot_be_determined() -> None:
    shell = FakeShell([BAD], rev_list=None)
    out = epic_node.prepare(455, "o/r", "prev", shell)
    assert out["reason"] == "bad-name-has-commits" and shell.current == BAD


_GH_STUB = """#!/bin/bash
case "$1 $2" in
  "issue view") printf '%s\\n' "E2.6h — Kill table → finish" ;;
  "issue develop")
    case " $* " in *" --list "*) printf '%s\\tx\\n' "$GH_BRANCH"; exit 0 ;; esac
    [ -n "$GH_FAIL" ] && exit 1
    while [ $# -gt 0 ]; do [ "$1" = --name ] && name="$2"; shift; done
    git checkout -q -b "$name" ;;
esac
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    work = tmp_path / "work"
    work.mkdir()
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text(_GH_STUB)
    gh.chmod(0o755)
    env["PATH"] = f"{gh.parent}:{os.environ['PATH']}"
    for k in list(os.environ):
        monkeypatch.delenv(k)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(work)

    def git(*a: str) -> None:
        subprocess.run(
            ["git", "-c", "user.email=t@t", "-c", "user.name=t", *a],
            check=True,
            capture_output=True,
        )

    git("init", "-q", "-b", "prev")
    git("commit", "-q", "--allow-empty", "-m", "base")

    def make(branch: str, extra_commit: bool) -> None:
        git("checkout", "-q", "-b", branch)
        if extra_commit:
            git("commit", "-q", "--allow-empty", "-m", "work")
        git("checkout", "-q", "prev")
        monkeypatch.setenv("GH_BRANCH", branch)

    return make


def _current() -> str:
    return subprocess.run(
        ["git", "branch", "--show-current"], capture_output=True, text=True
    ).stdout.strip()


def _prepare():
    return epic_node.prepare(455, "o/r", "prev", epic_node._default_run_shell)


def test_prepare_recreates_fresh_bad_branch_with_ascii_name(repo) -> None:
    repo(BAD, False)
    out = _prepare()
    cur = _current()
    assert out["status"] == "ready" and out["recreated_from"] == BAD
    assert epic_node.ALLOWLIST.match(cur) and cur.startswith("455-")
    assert "→" not in cur and out["branch"] == cur


def test_prepare_halts_when_bad_branch_has_commits(repo) -> None:
    repo(BAD, True)
    out = _prepare()
    assert out["reason"] == "bad-name-has-commits"
    assert _current() == BAD


def test_prepare_halts_when_recreate_fails(repo, monkeypatch) -> None:
    repo(BAD, False)
    monkeypatch.setenv("GH_FAIL", "1")
    out = _prepare()
    assert out["reason"] == "recreate-failed"
    assert "Do not rename" in out["message"]
    assert _current() == BAD


def test_prepare_leaves_valid_branch_alone(repo) -> None:
    repo("455-ok-slug", True)
    out = _prepare()
    assert out["status"] == "ready" and out["branch"] == "455-ok-slug"
    assert out["recreated_from"] is None and _current() == "455-ok-slug"
