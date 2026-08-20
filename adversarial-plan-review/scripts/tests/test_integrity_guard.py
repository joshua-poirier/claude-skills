import json
import pathlib
import subprocess
import sys

import pytest
from integrity_guard import _sanitize, diff_git_state

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "integrity_guard.py"


def _state(head="abc123", branch="main", worktrees=None, status=None):
    return {
        "head": head,
        "branch": branch,
        "worktrees": worktrees or [],
        "status": status or [],
    }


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
        head="def456",
        branch="rogue",
        worktrees=["/repo", "/repo/.worktrees/x"],
        status=["?? rogue.py"],
    )
    result = diff_git_state(before, after)
    assert result["violated"] is True
    assert len(result["reasons"]) == 4


def test_new_untracked_file_is_violated() -> None:
    """A rogue agent writing files without committing (half of the mutation
    classes #422's requirement names) must be caught by the status
    fingerprint, not just commit/worktree-shaped mutations."""
    result = diff_git_state(_state(), _state(status=["?? rogue.py"]))
    assert result["violated"] is True
    assert any("working-tree status changed" in r for r in result["reasons"])


def test_staged_change_is_violated() -> None:
    result = diff_git_state(
        _state(status=[" M src/app.py"]), _state(status=["M  src/app.py"])
    )
    assert result["violated"] is True
    assert any("working-tree status changed" in r for r in result["reasons"])


def test_disappearing_status_line_is_violated() -> None:
    """A rogue `git checkout -- <file>` / `git stash` destroying the
    operator's uncommitted work removes status lines without adding any —
    that must trip the guard too."""
    result = diff_git_state(_state(status=[" M src/app.py"]), _state(status=[]))
    assert result["violated"] is True
    assert any("working-tree status changed" in r for r in result["reasons"])


def test_excluded_path_status_change_is_not_violated() -> None:
    """The plan file is the plan-reviser's one legitimate write — its status
    change must not trip the guard when excluded at that dispatch site."""
    result = diff_git_state(
        _state(), _state(status=[" M docs/plan.md"]), exclude=("docs/plan.md",)
    )
    assert result == {"violated": False, "reasons": []}


def test_exclude_does_not_mask_other_paths() -> None:
    result = diff_git_state(
        _state(),
        _state(status=[" M docs/plan.md", "?? rogue.py"]),
        exclude=("docs/plan.md",),
    )
    assert result["violated"] is True
    assert any("rogue.py" in r for r in result["reasons"])


def test_exclude_matches_rename_lines_on_either_side() -> None:
    result = diff_git_state(
        _state(),
        _state(status=["R  docs/plan.md -> docs/plan-v2.md"]),
        exclude=("docs/plan.md", "docs/plan-v2.md"),
    )
    assert result == {"violated": False, "reasons": []}


def test_rename_with_only_one_side_excluded_is_violated() -> None:
    """A rename line is excluded only when ALL its paths are excluded —
    otherwise `git mv docs/plan.md stolen.md` (plan path on the origin
    side), or a rename of any tracked file TO the plan path (masking that
    file's disappearance), would silently pass at the plan-reviser site."""
    stolen = diff_git_state(
        _state(),
        _state(status=["R  docs/plan.md -> stolen.md"]),
        exclude=("docs/plan.md",),
    )
    assert stolen["violated"] is True
    masked = diff_git_state(
        _state(),
        _state(status=["R  src/app.py -> docs/plan.md"]),
        exclude=("docs/plan.md",),
    )
    assert masked["violated"] is True


def test_status_change_reason_is_sanitized() -> None:
    result = diff_git_state(_state(), _state(status=["?? rogue\x1b[31m.py"]))
    reason = next(r for r in result["reasons"] if "working-tree status" in r)
    assert "\x1b" not in reason


def test_head_move_reason_is_sanitized() -> None:
    """In `diff` mode the snapshots are read from on-disk JSON a rogue agent
    can forge — a forged `head` with control characters must not land
    unsanitized in the terminal or the committed run-metrics log."""
    result = diff_git_state(_state(head="abc123"), _state(head="def\x1b[31m456"))
    reason = next(r for r in result["reasons"] if "HEAD moved" in r)
    assert "\x1b" not in reason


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
    assert set(payload) == {"head", "branch", "worktrees", "status"}
    assert isinstance(payload["head"], str) and payload["head"]
    assert isinstance(payload["worktrees"], list)
    assert isinstance(payload["status"], list)


def test_main_snapshot_and_diff_catch_uncommitted_write_end_to_end(
    tmp_path: pathlib.Path,
) -> None:
    """Full CLI round-trip against a real repo: snapshot, write an untracked
    file (the uncommitted-mutation class the status fingerprint exists to
    catch), snapshot again, diff -> violated."""
    _init_repo(tmp_path)
    before = subprocess.run(
        [sys.executable, str(SCRIPT), "snapshot"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    (tmp_path / "before.json").write_text(before)
    (tmp_path / "rogue.py").write_text("print('rogue')\n")
    after = subprocess.run(
        [sys.executable, str(SCRIPT), "snapshot"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    (tmp_path / "after.json").write_text(after)
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "diff",
            str(tmp_path / "before.json"),
            str(tmp_path / "after.json"),
            "--exclude",
            "before.json",
            "--exclude",
            "after.json",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["violated"] is True
    assert any("rogue.py" in r for r in payload["reasons"])


def test_main_exclude_tracked_file_modification_round_trip(
    tmp_path: pathlib.Path,
) -> None:
    """The Phase 4 legitimate-write scenario end to end: modify a tracked
    plan file, exclude it, expect no violation. An unstaged modification's
    porcelain line starts with a space (" M plan.md") — this pins that
    snapshot capture preserves it (a whole-stdout strip() eats the first
    line's leading space, corrupting the path extraction so the exclusion
    never matches and every apply-mode run aborts spuriously)."""
    repo = tmp_path / "repo"
    out = tmp_path / "out"
    repo.mkdir()
    out.mkdir()
    _init_repo(repo)
    (repo / "plan.md").write_text("v1\n")
    subprocess.run(["git", "add", "plan.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "add plan"], cwd=repo, check=True)

    def _snapshot(dest: pathlib.Path) -> None:
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "snapshot"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        )
        dest.write_text(proc.stdout)

    _snapshot(out / "before.json")
    (repo / "plan.md").write_text("v2 — revised by plan-reviser\n")
    _snapshot(out / "after.json")
    after_state = json.loads((out / "after.json").read_text())
    assert " M plan.md" in after_state["status"]  # leading space preserved
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "diff",
            str(out / "before.json"),
            str(out / "after.json"),
            "--exclude",
            "plan.md",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(proc.stdout) == {"violated": False, "reasons": []}


def test_main_diff_exclude_without_value_exits_1(tmp_path: pathlib.Path) -> None:
    before_path = tmp_path / "before.json"
    after_path = tmp_path / "after.json"
    before_path.write_text(json.dumps(_state()))
    after_path.write_text(json.dumps(_state()))
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "diff",
            str(before_path),
            str(after_path),
            "--exclude",
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "usage: integrity_guard.py" in proc.stderr


def test_main_diff_with_snapshot_missing_status_key_fails_open(
    tmp_path: pathlib.Path,
) -> None:
    """A pre-status-fingerprint snapshot (no "status" key) raises KeyError
    inside diff_git_state — the CLI must treat it as a guard malfunction
    (fail open, exit 1), not a violation and not a crash."""
    before_path = tmp_path / "before.json"
    after_path = tmp_path / "after.json"
    old_shape = {"head": "abc123", "branch": "main", "worktrees": []}
    before_path.write_text(json.dumps(old_shape))
    after_path.write_text(json.dumps(old_shape))
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "diff", str(before_path), str(after_path)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "integrity_guard diff failed" in proc.stderr
    assert proc.stdout == ""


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
