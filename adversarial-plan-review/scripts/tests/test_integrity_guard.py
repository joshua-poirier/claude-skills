import json
import pathlib
import subprocess
import sys

import pytest
from integrity_guard import _sanitize, diff_git_state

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


def test_branch_change_reason_strips_control_characters() -> None:
    """A rogue agent's branch name is untrusted (it authored it), and this
    reason string is later written verbatim into a committed run-metrics
    log — non-printable characters must not survive into it."""
    result = diff_git_state(
        _state(branch="main"), _state(branch="rogue\x00\x1b[31mbranch")
    )
    reason = next(r for r in result["reasons"] if "checked-out branch changed" in r)
    assert "\x00" not in reason
    assert "\x1b" not in reason


def test_branch_change_reason_truncates_long_names() -> None:
    result = diff_git_state(_state(branch="main"), _state(branch="x" * 500))
    reason = next(r for r in result["reasons"] if "checked-out branch changed" in r)
    assert len(reason) < 500
    assert "...(truncated)" in reason


def test_sanitize_leaves_short_printable_strings_unchanged() -> None:
    assert _sanitize("feature/my-branch") == "feature/my-branch"


def test_sanitize_output_never_exceeds_max_len() -> None:
    """The truncation suffix must be counted against max_len, not appended
    on top of it — otherwise the length cap it exists to enforce is not
    actually enforced."""
    assert len(_sanitize("x" * 500, max_len=100)) <= 100


def test_sanitize_never_exceeds_max_len_shorter_than_suffix() -> None:
    """A max_len smaller than the "...(truncated)" suffix itself must not
    invert the cap: Python's negative-index slicing (cleaned[:negative])
    keeps everything except the last few characters rather than producing
    an empty/short prefix, which would make the "capped" output longer
    than the uncapped input."""
    assert len(_sanitize("x" * 500, max_len=5)) <= 5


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


def test_main_diff_with_missing_file_exits_1(tmp_path: pathlib.Path) -> None:
    """The `diff` branch must fail open the same way `snapshot` does — a
    missing snapshot file is a guard malfunction, not a violation."""
    before_path = tmp_path / "before.json"
    before_path.write_text(json.dumps(_state()))
    missing_path = tmp_path / "does-not-exist.json"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "diff", str(before_path), str(missing_path)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "integrity_guard diff failed" in proc.stderr
    assert proc.stdout == ""


def test_main_diff_with_malformed_json_exits_1(tmp_path: pathlib.Path) -> None:
    """Same fail-open contract for a snapshot file that isn't valid JSON."""
    before_path = tmp_path / "before.json"
    after_path = tmp_path / "after.json"
    before_path.write_text(json.dumps(_state()))
    after_path.write_text("not valid json")
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "diff", str(before_path), str(after_path)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "integrity_guard diff failed" in proc.stderr
    assert proc.stdout == ""


def test_capture_git_state_unicode_decode_error_propagates(monkeypatch) -> None:
    """subprocess.run(text=True) can raise UnicodeDecodeError on git output
    that isn't valid in the platform's preferred encoding; capture_git_state()
    is not the fail-open boundary, so it must propagate rather than swallow."""
    import integrity_guard

    def _boom(*args, **kwargs):
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

    monkeypatch.setattr(integrity_guard.subprocess, "run", _boom)
    with pytest.raises(UnicodeDecodeError):
        integrity_guard.capture_git_state()


def test_main_diff_with_non_dict_json_exits_1(tmp_path: pathlib.Path) -> None:
    """A syntactically valid but non-dict snapshot (e.g. `[]` or `null`)
    parses cleanly but raises TypeError on the after["head"] lookup inside
    diff_git_state() — must fail open like every other malformed-input case."""
    before_path = tmp_path / "before.json"
    after_path = tmp_path / "after.json"
    before_path.write_text(json.dumps(_state()))
    after_path.write_text("null")
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "diff", str(before_path), str(after_path)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "integrity_guard diff failed" in proc.stderr
    assert proc.stdout == ""


def test_main_diff_with_invalid_utf8_file_exits_1(tmp_path: pathlib.Path) -> None:
    """A snapshot file containing bytes invalid under the "utf-8" encoding
    (e.g. a corrupted or adversarially-crafted after.json) must fail open
    like every other malformed-input case, not crash with an unhandled
    UnicodeDecodeError."""
    before_path = tmp_path / "before.json"
    after_path = tmp_path / "after.json"
    before_path.write_text(json.dumps(_state()))
    after_path.write_bytes(b'{"head": "\xff\xfe invalid utf-8"}')
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "diff", str(before_path), str(after_path)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "integrity_guard diff failed" in proc.stderr
    assert proc.stdout == ""
