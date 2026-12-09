# adversarial-review/scripts/tests/test_check_deletion_integrity.py
import os
import subprocess  # nosec B404

import pytest
from check_deletion_integrity import check_deletion_integrity


def _make_runner(deleted_files: list[str], present_in_index: list[str]):
    """Return a fake shell runner for check_deletion_integrity."""

    def run_shell(cmd: list[str]) -> str:
        if "--diff-filter=D" in cmd:
            return "\0".join(deleted_files)
        # git ls-files <path> returns the path if tracked, empty if not
        for path in present_in_index:
            if cmd[-1] == path:
                return path
        return ""

    return run_shell


def test_no_deleted_files_returns_empty():
    runner = _make_runner(deleted_files=[], present_in_index=[])
    result = check_deletion_integrity("origin/main", runner)
    assert result == []


def test_deleted_file_absent_from_index_returns_empty():
    runner = _make_runner(
        deleted_files=["src/foo.py"],
        present_in_index=[],
    )
    result = check_deletion_integrity("origin/main", runner)
    assert result == []


def test_deleted_file_present_in_index_is_returned():
    runner = _make_runner(
        deleted_files=["src/foo.py"],
        present_in_index=["src/foo.py"],
    )
    result = check_deletion_integrity("origin/main", runner)
    assert result == ["src/foo.py"]


def test_multiple_offenders_all_returned():
    runner = _make_runner(
        deleted_files=["a.py", "b.py", "c.py"],
        present_in_index=["a.py", "c.py"],
    )
    result = check_deletion_integrity("origin/main", runner)
    assert sorted(result) == ["a.py", "c.py"]


def test_mix_absent_and_present():
    runner = _make_runner(
        deleted_files=["keep.py", "gone.py"],
        present_in_index=["keep.py"],
    )
    result = check_deletion_integrity("origin/main", runner)
    assert result == ["keep.py"]


def test_run_shell_error_propagates():
    def failing_runner(cmd: list[str]) -> str:
        raise RuntimeError("git not found")

    with pytest.raises(RuntimeError, match="git not found"):
        check_deletion_integrity("origin/main", failing_runner)


def test_ls_files_uses_end_of_options_separator():
    # Paths starting with '-' must be preceded by '--' to prevent option injection.
    # This test fails if the implementation drops the '--' separator.
    commands_seen: list[list[str]] = []

    def run_shell(cmd: list[str]) -> str:
        commands_seen.append(cmd)
        if "--diff-filter=D" in cmd:
            return "-deleted-file.py"
        return "-deleted-file.py"

    check_deletion_integrity("origin/main", run_shell)

    ls_files_calls = [c for c in commands_seen if "ls-files" in c]
    assert ls_files_calls, "Expected at least one git ls-files call"
    for cmd in ls_files_calls:
        assert "--" in cmd, f"'--' separator missing from ls-files command: {cmd}"
        assert cmd.index("--") < cmd.index("-deleted-file.py"), (
            f"'--' must precede the path in: {cmd}"
        )


@pytest.mark.parametrize(
    "name", ["caf\u00e9.py", "tab\there.py", 'quo"te.py', "sp ace.py"]
)
def test_real_repo_indexed_file_missing_from_worktree_is_offender(
    tmp_path, monkeypatch, name
):
    def git(*args):
        subprocess.run(  # nosec B603 B607
            ["git", "-C", str(tmp_path), *args], check=True, capture_output=True
        )

    git("init", "-q")
    for key, value in (("user.email", "t@example.com"), ("user.name", "t")):
        git("config", key, value)
    (tmp_path / name).write_text("x\n")
    (tmp_path / "keep.py").write_text("k\n")
    git("add", "-A")
    git("commit", "-qm", "base")
    os.remove(tmp_path / name)
    monkeypatch.chdir(tmp_path)
    assert check_deletion_integrity("HEAD") == [name]
