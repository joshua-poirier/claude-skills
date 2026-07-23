# adversarial-review/scripts/tests/test_check_target_conflict.py
import subprocess

import pytest
from check_target_conflict import _CONFLICT_RE, _default_runner, check_target_conflict


def _payload(files):
    return {"base_ref": "c289744a", "round": 1, "files": files}


def _file(path, start_line=10, end_line=14, side="new"):
    return {
        "path": path,
        "side": side,
        "hunks": [{"start_line": start_line, "end_line": end_line, "content": ["..."]}],
        "renamed_from": None,
    }


def _rev_parse_ok(cmd):
    assert cmd == ["git", "rev-parse", "--verify", "origin/main"]
    return "deadbeef"


CLEAN_MERGE_TREE = (0, "2ad444a66b3739d493e9caf85b5ded7e5ef214a7\n")

CONFLICT_MERGE_TREE = (
    1,
    "7173ee177118752fb139820196f82652379a8f7c\n"
    "100644 a29bdeb434d874c9b1d8969c40c42161b03fafdc 1\tf.txt\n"
    "100644 f15d4b4a143c164b5e380b8e413e7f5da2f82c7f 2\tf.txt\n"
    "100644 1863db64041218d96066fab7f65d83ebd05af45e 3\tf.txt\n"
    "\n"
    "Auto-merging f.txt\n"
    "CONFLICT (content): Merge conflict in f.txt\n",
)


def _patch_resolve(monkeypatch, ref="origin/main"):
    def fake_resolve(cli, cfg=".adversarial-review.yaml"):
        assert cli is None, (
            "check_target_conflict must call resolve_base_ref with cli_base=None"
        )
        return ref

    monkeypatch.setattr("check_target_conflict.resolve_base_ref", fake_resolve)


def test_clean_merge_returns_empty(monkeypatch):
    _patch_resolve(monkeypatch)
    result = check_target_conflict(
        _payload([]),
        run_shell=_rev_parse_ok,
        run_merge_tree=lambda ref, root: CLEAN_MERGE_TREE,
    )
    assert result == []


def test_conflict_in_touched_path_returns_finding(monkeypatch):
    _patch_resolve(monkeypatch)
    result = check_target_conflict(
        _payload([_file("f.txt", start_line=1, end_line=1)]),
        run_shell=_rev_parse_ok,
        run_merge_tree=lambda ref, root: CONFLICT_MERGE_TREE,
    )
    assert len(result) == 1
    finding = result[0]
    assert finding["file"] == "f.txt"
    assert finding["side"] == "new"
    assert finding["start_line"] == 1
    assert finding["end_line"] == 1
    assert finding["severity"] == "high"
    assert "f.txt" in finding["title"]
    assert "origin/main" in finding["title"]
    assert "explanation" in finding and "suggestion" in finding


def test_conflict_without_anchor_is_dropped(monkeypatch):
    # Path is conflicted but diff_payload has no "new"-side entry for it
    # (e.g. this PR deleted the file) — no valid hunk to anchor to.
    _patch_resolve(monkeypatch)
    result = check_target_conflict(
        _payload([_file("f.txt", side="old")]),
        run_shell=_rev_parse_ok,
        run_merge_tree=lambda ref, root: CONFLICT_MERGE_TREE,
    )
    assert result == []


def test_nonzero_exit_with_no_parseable_conflict_returns_empty(monkeypatch):
    # A real git error unrelated to content conflicts (e.g. bad revision,
    # unsupported git version) — conservative: do not invent findings when
    # nothing is attributable, mirroring check_ruff_format's convention.
    _patch_resolve(monkeypatch)
    result = check_target_conflict(
        _payload([_file("f.txt")]),
        run_shell=_rev_parse_ok,
        run_merge_tree=lambda ref, root: (128, "fatal: not a valid object name\n"),
    )
    assert result == []


def test_target_ref_not_found_locally_propagates(monkeypatch):
    _patch_resolve(monkeypatch)

    def failing_rev_parse(cmd):
        raise RuntimeError("fatal: Needed a single revision")

    with pytest.raises(RuntimeError, match="Needed a single revision"):
        check_target_conflict(
            _payload([]),
            run_shell=failing_rev_parse,
            run_merge_tree=lambda ref, root: CLEAN_MERGE_TREE,
        )


def test_multiple_conflicts_all_returned(monkeypatch):
    _patch_resolve(monkeypatch)
    merge_tree_output = (
        1,
        "sometreeid\n\nAuto-merging a.py\nCONFLICT (content): Merge conflict in a.py\n"
        "Auto-merging b.py\nCONFLICT (content): Merge conflict in b.py\n",
    )
    result = check_target_conflict(
        _payload([_file("a.py"), _file("b.py")]),
        run_shell=_rev_parse_ok,
        run_merge_tree=lambda ref, root: merge_tree_output,
    )
    assert sorted(f["file"] for f in result) == ["a.py", "b.py"]


def test_conflict_re_ignores_non_content_conflict_message():
    # Regression pin: a rename/delete CONFLICT message doesn't end in
    # "Merge conflict in <path>", so _CONFLICT_RE must not match it at all
    # (the old `.*\bin (.+)$` pattern greedily captured trailing garbage
    # like "origin/main." here — masked in check_target_conflict's output
    # only because that garbage never matches a real diff_payload path).
    line = (
        "CONFLICT (rename/delete): a.txt renamed to b.txt in HEAD, "
        "but deleted in origin/main."
    )
    assert _CONFLICT_RE.match(line) is None


def test_default_runner_honors_cwd(tmp_path):
    # The rev-parse existence guard must run in repo_root, not the process
    # cwd (issue #320): merge-tree uses cwd=repo_root, so the guard has to
    # check the same repo or it protects the wrong one. This pins that
    # _default_runner passes cwd through to subprocess.
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    top = _default_runner(["git", "rev-parse", "--show-toplevel"], cwd=str(tmp_path))
    assert top.endswith(tmp_path.name)


def test_default_run_shell_binds_repo_root(tmp_path, monkeypatch):
    # End-to-end regression pin for the repo_root guard binding (issue #320).
    # `HEAD` resolves in the process cwd (this repo) but NOT in the fresh
    # empty repo used as repo_root. So this test DISCRIMINATES the fix from
    # the bug: with cwd=repo_root the guard runs in the empty repo, HEAD is
    # unresolvable, and it raises (pass); with the old cwd="." bug the guard
    # runs in the process cwd where HEAD resolves, passes, and no exception
    # is raised (fail). A ref absent in *both* repos would not discriminate.
    _patch_resolve(monkeypatch, ref="HEAD")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    with pytest.raises(RuntimeError):
        check_target_conflict(
            _payload([]),
            repo_root=str(tmp_path),
            run_merge_tree=lambda ref, root: CLEAN_MERGE_TREE,
        )


def test_pinned_base_ref_does_not_suppress_detection(monkeypatch):
    # The whole point of issue #320: even when base_ref (used for the diff)
    # is pinned to a frozen merge-base SHA, resolve_base_ref (called with
    # cli_base=None) must independently re-derive the tracked branch and
    # still detect the conflict.
    _patch_resolve(monkeypatch, ref="origin/main")
    result = check_target_conflict(
        _payload([_file("f.txt", start_line=1, end_line=1)]),
        run_shell=_rev_parse_ok,
        run_merge_tree=lambda ref, root: CONFLICT_MERGE_TREE,
    )
    assert len(result) == 1
