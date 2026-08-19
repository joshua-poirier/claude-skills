import json
import pathlib
import subprocess
import sys

import pytest
from integrity_guard import diff_git_state

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "integrity_guard.py"


def _state(head="abc123", branch="main", worktrees=None):
    return {"head": head, "branch": branch, "worktrees": worktrees or []}


def test_unchanged_state_is_not_violated() -> None:
    assert diff_git_state(_state(), _state()) == {"violated": False, "reasons": []}


def test_head_move_is_violated() -> None:
    result = diff_git_state(_state(head="abc123"), _state(head="def456"))
    assert result["violated"] is True
    assert "HEAD moved: abc123 -> def456" in result["reasons"]


def test_branch_change_is_violated() -> None:
    result = diff_git_state(_state(branch="main"), _state(branch="rogue-branch"))
    assert result["violated"] is True
    assert any("checked-out branch changed" in r for r in result["reasons"])


def test_new_worktree_is_violated() -> None:
    result = diff_git_state(
        _state(worktrees=["/repo"]),
        _state(worktrees=["/repo", "/repo/.worktrees/rogue"]),
    )
    assert result["violated"] is True
    assert any("new git worktree" in r for r in result["reasons"])


def test_removed_worktree_alone_is_not_violated() -> None:
    result = diff_git_state(
        _state(worktrees=["/repo", "/repo/.worktrees/old"]),
        _state(worktrees=["/repo"]),
    )
    assert result == {"violated": False, "reasons": []}


def test_multiple_violations_all_reported() -> None:
    before = _state(head="abc123", branch="main", worktrees=["/repo"])
    after = _state(
        head="def456", branch="rogue", worktrees=["/repo", "/repo/.worktrees/x"]
    )
    result = diff_git_state(before, after)
    assert result["violated"] is True
    assert len(result["reasons"]) == 3


def test_capture_git_state_failure_propagates(monkeypatch) -> None:
    """capture_git_state() raises on any git failure (empty repo, no git
    binary, transient index lock); it is not itself the fail-open boundary
    — the CLI's `snapshot` branch in `__main__` is (see Step 3)."""
    import subprocess

    import integrity_guard

    def _boom(*args, **kwargs):
        raise subprocess.CalledProcessError(1, ["git"])

    monkeypatch.setattr(integrity_guard.subprocess, "run", _boom)
    with pytest.raises(subprocess.CalledProcessError):
        integrity_guard.capture_git_state()


def _init_repo(repo: pathlib.Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"], cwd=repo, check=True
    )
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    subprocess.run(
        ["git", "commit", "-q", "--allow-empty", "-m", "init"], cwd=repo, check=True
    )


def test_main_snapshot_prints_valid_git_state_json(tmp_path: pathlib.Path) -> None:
    """Pins the CLI entry point's `snapshot` branch against a real repo,
    mirroring test_resolve_model.py's subprocess-based __main__ pin."""
    _init_repo(tmp_path)
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "snapshot"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert set(payload) == {"head", "branch", "worktrees"}
    assert isinstance(payload["head"], str) and payload["head"]
    assert isinstance(payload["worktrees"], list)


def test_main_diff_prints_expected_json_for_real_snapshot_files(
    tmp_path: pathlib.Path,
) -> None:
    before_path = tmp_path / "before.json"
    after_path = tmp_path / "after.json"
    before_path.write_text(json.dumps(_state(head="abc123")))
    after_path.write_text(json.dumps(_state(head="def456")))
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "diff", str(before_path), str(after_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["violated"] is True
    assert "HEAD moved: abc123 -> def456" in payload["reasons"]


def test_main_no_args_prints_usage_and_exits_1() -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "usage: integrity_guard.py" in proc.stderr
    assert proc.stdout == ""


def test_main_snapshot_in_non_git_dir_exits_1(tmp_path: pathlib.Path) -> None:
    """Exercises the CLI-layer fail-open boundary directly, not the SKILL.md
    guard behavior (which doesn't exist until Task 3)."""
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "snapshot"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "integrity_guard snapshot failed" in proc.stderr
    assert proc.stdout == ""
