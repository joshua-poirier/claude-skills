"""Regression guard for issue #499: a stacked epic can conflict with main
while every PR shows CLEAN (GitHub compares each PR only against its own
base). SKILL.md's "Drift check against main" section runs `git merge-tree`
for every node branch. These tests pin that the section is wired into Step 4
and Step 6, and run the real fenced bash block against a throwaway repo so
the exit-code/outcome logic cannot regress unnoticed."""

import os
import pathlib
import re
import subprocess

import pytest

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent / "skills" / "epic-pickup" / "SKILL.md"
).read_text()

HEADING = "## Drift check against main"
SECTION = SKILL_MD[SKILL_MD.index(HEADING) :]
SNIPPET = re.search(r"```bash\n(.*?)```", SECTION, re.S).group(1)  # type: ignore[union-attr]


def _git_ok() -> bool:
    out = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout
    m = re.search(r"(\d+)\.(\d+)", out)
    return bool(m) and (int(m[1]), int(m[2])) >= (2, 38)


pytestmark = pytest.mark.skipif(not _git_ok(), reason="needs git >= 2.38")

ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}


def _git(cwd: pathlib.Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True)


def _commit(repo: pathlib.Path, name: str, text: str) -> None:
    (repo / name).write_text(text)
    _git(repo, "add", name)
    _git(repo, "commit", "-m", f"{name}={text}")


def _make_repo(tmp_path: pathlib.Path, with_origin: bool = True) -> pathlib.Path:
    repo = tmp_path / "work"
    _git(tmp_path, "init", "-b", "main", str(repo))
    _commit(repo, "a.txt", "base\n")
    _git(repo, "branch", "clean")  # forks before main moves, touches other file
    _commit(repo, "a.txt", "main side\n")
    _git(repo, "checkout", "-b", "clash", "HEAD~1")
    _commit(repo, "a.txt", "branch side\n")
    _git(repo, "checkout", "clean")
    _commit(repo, "b.txt", "other\n")
    _git(repo, "checkout", "main")
    if with_origin:
        _git(tmp_path, "init", "--bare", "-b", "main", str(tmp_path / "origin.git"))
        _git(repo, "remote", "add", "origin", str(tmp_path / "origin.git"))
        _git(repo, "push", "origin", "main", "clean", "clash")
    return repo


def _run(repo: pathlib.Path, branches: str) -> str:
    script = SNIPPET.replace("<branches>", "\n".join(branches.split()))
    res = subprocess.run(
        ["bash", "-c", script], cwd=repo, env=ENV, capture_output=True, text=True
    )
    return res.stdout


def test_section_wired_into_step4_and_step6() -> None:
    assert "git merge-tree --write-tree" in SECTION
    step4 = SKILL_MD[SKILL_MD.index("## Step 4") : SKILL_MD.index("## Step 5")]
    step6 = SKILL_MD[SKILL_MD.index("## Step 6") : SKILL_MD.index(HEADING)]
    assert "Drift check against main" in step4
    assert "Drift check against main" in step6


def test_conflicting_branch_is_reported_with_file(tmp_path: pathlib.Path) -> None:
    out = _run(_make_repo(tmp_path), "clean clash")
    assert "drift: clash" in out
    assert "a.txt" in out
    assert "drift: clean" not in out
    assert "Drift: 1/2" in out


def test_all_clean(tmp_path: pathlib.Path) -> None:
    assert "Drift: none" in _run(_make_repo(tmp_path), "clean")


def test_missing_branch_is_unknown_never_none(tmp_path: pathlib.Path) -> None:
    out = _run(_make_repo(tmp_path), "clean nope")
    assert "check failed: nope" in out
    assert "Drift: unknown" in out
    assert "Drift: none" not in out


def test_invalid_branch_name_is_skipped_unchecked(tmp_path: pathlib.Path) -> None:
    out = _run(_make_repo(tmp_path), "--upload-pack=x")
    assert "invalid branch name" in out
    assert "Drift: unknown" in out


def test_branch_names_are_data_not_shell_syntax(tmp_path: pathlib.Path) -> None:
    marker = tmp_path / "pwned"
    repo = _make_repo(tmp_path)
    script = SNIPPET.replace("<branches>", f"x;touch {marker}\n$(touch {marker})")
    subprocess.run(["bash", "-c", script], cwd=repo, env=ENV, capture_output=True)
    assert not marker.exists()


def test_no_origin_is_unknown(tmp_path: pathlib.Path) -> None:
    out = _run(_make_repo(tmp_path, with_origin=False), "clean")
    assert "Drift: unknown — could not fetch origin" in out
