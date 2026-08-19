import pytest

from integrity_guard import diff_git_state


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
    after = _state(head="def456", branch="rogue", worktrees=["/repo", "/repo/.worktrees/x"])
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
