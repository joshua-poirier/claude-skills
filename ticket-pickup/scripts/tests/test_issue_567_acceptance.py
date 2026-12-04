from collections.abc import Callable
from pathlib import Path

import acceptance_test_guard as guard
import pytest
import ticket_read

TARGET = "tests/test_issue_567_acceptance.py"
CONTENT = "def test_x():\n    assert 1\n"
Shell = Callable[[list[str]], str]


def git(repo: Path, *args: str) -> str:
    return ticket_read._default_run_shell(["git", "-C", str(repo), *args])  # pyright: ignore[reportPrivateUsage]


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    git(root, "init", "-q")
    git(root, "config", "user.name", "t")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "commit.gpgsign", "false")
    for name in ("a.py", "b.py"):
        (root / name).write_text("orig\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    monkeypatch.chdir(root)
    return root


def _run(
    tmp_path: Path,
    path: str | None,
    before: Callable[[], object] | None = None,
    after: Callable[[], object] | None = None,
    run_shell: Shell = ticket_read._default_run_shell,  # pyright: ignore[reportPrivateUsage]
) -> dict[str, object]:
    run_dir = str(tmp_path / "run")
    if before:
        before()
    guard.baseline(run_dir, run_shell)
    if after:
        after()
    return guard.finalize(run_dir, 567, path, run_shell)


def test_guard_outcomes_against_temp_repo(repo: Path, tmp_path: Path) -> None:
    """Criterion: test_acceptance_test_guard.py covers happy path -> staged with one file."""
    result = _run(tmp_path, TARGET, after=lambda: (repo / TARGET).write_text(CONTENT))
    assert result["status"] == "staged"
    assert git(repo, "diff", "--cached", "--name-only").splitlines() == [TARGET]


def test_invalid_paths_not_committed_and_left(repo: Path, tmp_path: Path) -> None:
    """Criterion: symlink path, path outside repo, wrong basename -> not-committed, file left."""
    link = repo / TARGET
    result = _run(tmp_path, TARGET, after=lambda: link.symlink_to(repo / "a.py"))
    assert result["status"] == "not-committed"
    assert link.is_symlink()

    outside = tmp_path / "test_issue_567_acceptance.py"
    result = _run(
        tmp_path,
        "../test_issue_567_acceptance.py",
        after=lambda: outside.write_text(CONTENT),
    )
    assert result["status"] == "not-committed"
    assert outside.exists()

    wrong = repo / "tests/test_issue_999_acceptance.py"
    result = _run(
        tmp_path,
        "tests/test_issue_999_acceptance.py",
        after=lambda: wrong.write_text(CONTENT),
    )
    assert result["status"] == "not-committed"
    assert wrong.exists()


def test_extra_modified_file_reverted(repo: Path, tmp_path: Path) -> None:
    """Criterion: an extra modified file -> reverted and not-committed."""

    def after() -> None:
        (repo / TARGET).write_text(CONTENT)
        (repo / "b.py").write_text("evil\n")

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert (repo / "b.py").read_text() == "orig\n"


def test_file_dirty_at_baseline_untouched(repo: Path, tmp_path: Path) -> None:
    """Criterion: a file dirty at baseline is left untouched."""

    def before() -> None:
        (repo / "a.py").write_text("dirty\n")

    def after() -> None:
        (repo / TARGET).write_text(CONTENT)
        (repo / "b.py").write_text("evil\n")

    _run(tmp_path, TARGET, before=before, after=after)
    assert (repo / "a.py").read_text() == "dirty\n"


def test_changed_hook_reports_config(repo: Path, tmp_path: Path) -> None:
    """Criterion: a changed hook file -> changed_hash: "config"."""

    def after() -> None:
        (repo / TARGET).write_text(CONTENT)
        (repo / ".git" / "hooks" / "pre-commit").write_text("#!/bin/sh\nexit 0\n")

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert result["changed_hash"] == "config"


def test_denylisted_token_deletes_file(repo: Path, tmp_path: Path) -> None:
    """Criterion: a denylisted token -> file deleted."""
    result = _run(
        tmp_path,
        TARGET,
        after=lambda: (repo / TARGET).write_text(f"# {guard.DENYLIST[0]}\n"),
    )
    assert result["status"] == "not-committed"
    assert not (repo / TARGET).exists()


def test_target_dirty_at_baseline_skipped(repo: Path, tmp_path: Path) -> None:
    """Criterion: target dirty at baseline -> skipped."""
    result = _run(tmp_path, TARGET, before=lambda: (repo / TARGET).write_text(CONTENT))
    assert result["status"] == "skipped"


def test_never_runs_git_clean_or_checkout_dot(repo: Path, tmp_path: Path) -> None:
    """Criterion: the script never invokes `git clean` or `git checkout .`."""
    calls: list[list[str]] = []

    def run_shell(cmd: list[str]) -> str:
        calls.append(cmd)
        return ticket_read._default_run_shell(cmd)  # pyright: ignore[reportPrivateUsage]

    def after() -> None:
        (repo / TARGET).write_text(CONTENT)
        (repo / "b.py").write_text("evil\n")

    _run(tmp_path, TARGET, after=after, run_shell=run_shell)
    assert calls
    assert not any("clean" in c for c in calls)
    assert not any("checkout" in c and "." in c for c in calls)
