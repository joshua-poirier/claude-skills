# adversarial-review/scripts/tests/test_check_stale_base_overlap.py
import pytest
from check_stale_base_overlap import check_stale_base_overlap


def _payload(files):
    return {"base_ref": "origin/main", "round": 1, "files": files}


def _file(path, start_line=10, end_line=14, side="new"):
    return {
        "path": path,
        "side": side,
        "hunks": [{"start_line": start_line, "end_line": end_line, "content": ["..."]}],
        "renamed_from": None,
    }


def _make_runner(merge_base, base_tip, base_changed, pr_changed):
    """Return a fake shell runner for check_stale_base_overlap.

    Dispatches on cmd[1] (the git subcommand) and, for the two `git diff
    --name-only` calls, on the trailing ref argument.
    """

    def run_shell(cmd: list[str]) -> str:
        if cmd[1] == "merge-base":
            return merge_base
        if cmd[1] == "rev-parse":
            return base_tip
        if cmd[1] == "diff" and cmd[-1] == base_tip:
            return "\n".join(base_changed)
        if cmd[1] == "diff" and cmd[-1] == "HEAD":
            return "\n".join(pr_changed)
        raise AssertionError(f"unexpected command: {cmd}")

    return run_shell


def test_branch_not_behind_returns_empty():
    runner = _make_runner("sha1", "sha1", base_changed=[], pr_changed=[])
    result = check_stale_base_overlap(_payload([]), "origin/main", runner)
    assert result == []


def test_behind_but_no_overlap_returns_empty():
    runner = _make_runner(
        "sha1", "sha2", base_changed=["Makefile"], pr_changed=["src/foo.py"]
    )
    result = check_stale_base_overlap(
        _payload([_file("src/foo.py")]), "origin/main", runner
    )
    assert result == []


def test_behind_with_overlap_returns_finding():
    runner = _make_runner(
        "sha1", "sha2", base_changed=["Makefile"], pr_changed=["Makefile"]
    )
    result = check_stale_base_overlap(
        _payload([_file("Makefile", start_line=5, end_line=9)]),
        "origin/main",
        runner,
    )
    assert len(result) == 1
    finding = result[0]
    assert finding["file"] == "Makefile"
    assert finding["side"] == "new"
    assert finding["start_line"] == 5
    assert finding["end_line"] == 9
    assert finding["severity"] == "medium"
    assert "Makefile" in finding["title"]
    assert "origin/main" in finding["title"]
    assert "explanation" in finding and "suggestion" in finding


def test_multiple_overlapping_paths_all_returned():
    runner = _make_runner(
        "sha1",
        "sha2",
        base_changed=["a.py", "b.py", "c.py"],
        pr_changed=["a.py", "c.py"],
    )
    result = check_stale_base_overlap(
        _payload([_file("a.py"), _file("c.py")]), "origin/main", runner
    )
    assert sorted(f["file"] for f in result) == ["a.py", "c.py"]


def test_overlap_without_new_side_anchor_is_dropped():
    # Path is in the overlap set but diff_payload has no "new"-side entry for
    # it (e.g. this PR deleted the file) — no valid hunk to anchor to.
    runner = _make_runner(
        "sha1", "sha2", base_changed=["gone.py"], pr_changed=["gone.py"]
    )
    result = check_stale_base_overlap(
        _payload([_file("gone.py", side="old")]), "origin/main", runner
    )
    assert result == []


def test_run_shell_error_propagates():
    def failing_runner(cmd: list[str]) -> str:
        raise RuntimeError("git not found")

    with pytest.raises(RuntimeError, match="git not found"):
        check_stale_base_overlap(_payload([]), "origin/main", failing_runner)


def test_malformed_merge_base_raises_valueerror():
    # A real `git merge-base HEAD <ref>` (no `--all`) always returns at most
    # one SHA, but a misbehaving or custom `run_shell` could still return
    # empty or multi-line output. Either is malformed input to the downstream
    # `git diff` calls and must fail loudly rather than silently producing a
    # wrong "not behind" or crashing deep inside a git subprocess call.
    def multi_line_runner(cmd: list[str]) -> str:
        if cmd[1] == "merge-base":
            return "sha1\nsha2"
        raise AssertionError(f"unexpected command: {cmd}")

    with pytest.raises(ValueError, match="merge-base"):
        check_stale_base_overlap(_payload([]), "origin/main", multi_line_runner)


def test_renamed_file_overlap_not_detected():
    # Known v1 limitation: `git diff --name-only` (no -M/--find-renames) reports
    # a rename as delete-plus-add, so a base-side edit to the pre-rename path
    # does not intersect with this PR's post-rename path even though the
    # underlying content is the same file. This test pins the current
    # (non-detecting) behavior so a future change to this limitation is
    # deliberate, not accidental.
    runner = _make_runner(
        "sha1", "sha2", base_changed=["old_name.py"], pr_changed=["new_name.py"]
    )
    result = check_stale_base_overlap(
        _payload([_file("new_name.py")]), "origin/main", runner
    )
    assert result == []
