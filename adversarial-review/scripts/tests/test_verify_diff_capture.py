# adversarial-review/scripts/tests/test_verify_diff_capture.py
import os

import pytest
from verify_diff_capture import verify_diff_capture


def _payload(files):
    return {"base_ref": "origin/main", "round": 1, "files": files}


def _reader(tree):
    """Fake working-tree reader: maps repo-relative path -> list[str] of lines.
    Raises FileNotFoundError for absent paths, mirroring the real open()."""

    def read(path):
        if path not in tree:
            raise FileNotFoundError(path)
        return tree[path]

    return read


def test_faithful_added_file_no_divergence():
    files = [
        {
            "path": "src/foo.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [{"start_line": 1, "end_line": 3, "content": ["a", "b", "c"]}],
        }
    ]
    tree = {"src/foo.py": ["a", "b", "c"]}
    assert verify_diff_capture(_payload(files), _reader(tree)) == []


def test_content_mismatch_flagged():
    files = [
        {
            "path": "src/foo.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [{"start_line": 1, "end_line": 3, "content": ["a", "WRONG", "c"]}],
        }
    ]
    tree = {"src/foo.py": ["a", "b", "c"]}
    out = verify_diff_capture(_payload(files), _reader(tree))
    assert len(out) == 1
    assert out[0]["path"] == "src/foo.py"
    assert out[0]["reason"] == "content-mismatch"


def test_file_absent_flagged():
    files = [
        {
            "path": "src/ghost.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [{"start_line": 1, "end_line": 1, "content": ["x"]}],
        }
    ]
    out = verify_diff_capture(_payload(files), _reader({}))
    assert [d["reason"] for d in out] == ["file-absent"]


def test_line_count_short_flagged():
    # Diff claims a 5-line file; working tree has 3 lines -> phantom (the #214
    # "494-line version" failure, scaled down).
    files = [
        {
            "path": "build_oms_command.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [
                {"start_line": 1, "end_line": 5, "content": ["1", "2", "3", "4", "5"]}
            ],
        }
    ]
    tree = {"build_oms_command.py": ["1", "2", "3"]}
    out = verify_diff_capture(_payload(files), _reader(tree))
    assert [d["reason"] for d in out] == ["line-count-short"]


def test_mirror_truncation_flagged():
    # Diff captures only lines 1..3, but the working-tree file has 10 lines.
    # Lines 1..3 all match — only the mirror-truncation check catches this.
    # This is the actual #214 shape (494-line file captured as 200 lines).
    files = [
        {
            "path": "build_oms_command.py",
            "side": "new",
            "renamed_from": None,
            "new_file": True,
            "hunks": [{"start_line": 1, "end_line": 3, "content": ["1", "2", "3"]}],
        }
    ]
    tree = {"build_oms_command.py": [str(i) for i in range(1, 11)]}
    out = verify_diff_capture(_payload(files), _reader(tree))
    assert [d["reason"] for d in out] == ["line-count-mismatch"]


def test_modified_file_single_top_hunk_not_flagged():
    # A MODIFIED file (no new_file marker) whose single hunk starts at line 1
    # captures only the hunk window, not the whole file. This is a faithful
    # capture and must NOT be flagged as line-count-mismatch — the #214
    # false-positive that hard-aborted legitimate reviews.
    files = [
        {
            "path": "f.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [
                {
                    "start_line": 1,
                    "end_line": 4,
                    "content": ["CHANGED1", "line2", "line3", "line4"],
                }
            ],
        }
    ]
    tree = {"f.py": [f"line{i}" for i in range(1, 11)]}
    tree["f.py"][0] = "CHANGED1"  # line 1 edited; lines 5..10 not in the diff
    out = verify_diff_capture(_payload(files), _reader(tree))
    assert out == []


def test_new_file_truncated_capture_flagged():
    # A genuine new-file add captured short of the full file is still the
    # #214 truncation shape and must be flagged.
    files = [
        {
            "path": "added.py",
            "side": "new",
            "renamed_from": None,
            "new_file": True,
            "hunks": [{"start_line": 1, "end_line": 3, "content": ["1", "2", "3"]}],
        }
    ]
    tree = {"added.py": [str(i) for i in range(1, 11)]}
    out = verify_diff_capture(_payload(files), _reader(tree))
    assert [d["reason"] for d in out] == ["line-count-mismatch"]


def test_old_side_deletion_skipped():
    # Deleted files (side=old) are absent from the tree by design and are
    # already gated by check_deletion_integrity -> must NOT be flagged here.
    files = [
        {
            "path": "gone.py",
            "side": "old",
            "renamed_from": None,
            "hunks": [{"start_line": 1, "end_line": 2, "content": ["a", "b"]}],
        }
    ]
    assert verify_diff_capture(_payload(files), _reader({})) == []


def test_all_deletions_returns_empty_without_read():
    # When every file in the diff is a deletion (all side=old), verify_diff_capture
    # returns [] — a correct no-op. No reader call should be made.
    files = [
        {
            "path": "a.py",
            "side": "old",
            "renamed_from": None,
            "hunks": [{"start_line": 1, "end_line": 1, "content": ["x"]}],
        },
        {
            "path": "b.py",
            "side": "old",
            "renamed_from": None,
            "hunks": [{"start_line": 1, "end_line": 1, "content": ["y"]}],
        },
    ]
    assert verify_diff_capture(_payload(files), _reader({})) == []


def test_modified_file_context_offset_matches():
    # A modified-file hunk starting at line 10 maps content to absolute
    # new-side lines 10..12.
    files = [
        {
            "path": "src/bar.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [
                {
                    "start_line": 10,
                    "end_line": 12,
                    "content": ["ten", "eleven", "twelve"],
                }
            ],
        }
    ]
    tree = {
        "src/bar.py": [f"line{i}" for i in range(1, 9)]
        + ["nine", "ten", "eleven", "twelve", "thirteen"]
    }
    assert verify_diff_capture(_payload(files), _reader(tree)) == []


def test_trailing_whitespace_only_difference_tolerated():
    # Trailing whitespace difference must be tolerated (CRLF / editor artefacts).
    files = [
        {
            "path": "src/foo.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [{"start_line": 1, "end_line": 1, "content": ["a b   "]}],
        }
    ]
    tree = {"src/foo.py": ["a b"]}
    assert verify_diff_capture(_payload(files), _reader(tree)) == []


def test_leading_indentation_difference_flagged():
    # Leading indentation must NOT be collapsed — it is semantically significant
    # in Python/YAML/Go/Make. A phantom with wrong nesting must be detected.
    files = [
        {
            "path": "src/foo.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [{"start_line": 1, "end_line": 1, "content": ["    return True"]}],
        }
    ]
    tree = {"src/foo.py": ["return True"]}
    out = verify_diff_capture(_payload(files), _reader(tree))
    assert len(out) == 1
    assert out[0]["reason"] == "content-mismatch"


def test_renamed_file_verified_against_canonical_new_path():
    files = [
        {
            "path": "src/new_name.py",
            "side": "new",
            "renamed_from": "src/old_name.py",
            "hunks": [{"start_line": 1, "end_line": 1, "content": ["body"]}],
        }
    ]
    tree = {"src/new_name.py": ["body"]}
    assert verify_diff_capture(_payload(files), _reader(tree)) == []


def test_binary_or_empty_hunk_file_skipped_without_read():
    # A file with no content-bearing hunk (e.g. a binary add) has nothing to
    # verify; the reader must not even be called, so an absent path is fine.
    files = [
        {
            "path": "img.bin",
            "side": "new",
            "renamed_from": None,
            "hunks": [{"start_line": 0, "end_line": -1, "content": []}],
        }
    ]
    assert verify_diff_capture(_payload(files), _reader({})) == []


def test_unreadable_file_is_skipped_not_flagged():
    # OSError / UnicodeDecodeError is an environment/binary problem, not a
    # phantom diff. The file must be skipped (not flagged as a divergence) so
    # that a binary file forced through a text diff driver does not cause a
    # spurious FM-17 abort.
    def bad_reader(path):
        raise UnicodeDecodeError("utf-8", b"", 0, 1, "invalid")

    files = [
        {
            "path": "data.bin",
            "side": "new",
            "renamed_from": None,
            "hunks": [{"start_line": 1, "end_line": 1, "content": ["x"]}],
        }
    ]
    assert verify_diff_capture(_payload(files), bad_reader) == []


def test_one_report_per_file_even_with_multiple_bad_hunks():
    files = [
        {
            "path": "src/foo.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [
                {"start_line": 1, "end_line": 1, "content": ["WRONG1"]},
                {"start_line": 5, "end_line": 5, "content": ["WRONG2"]},
            ],
        }
    ]
    tree = {"src/foo.py": ["a", "b", "c", "d", "e"]}
    out = verify_diff_capture(_payload(files), _reader(tree))
    assert len(out) == 1  # first divergence flags the file; we stop there


def test_default_reader_resolves_against_repo_root(tmp_path):
    # Exercises the real reader via repo_root resolution and splitlines()
    # (trailing newline must NOT produce a phantom extra line).
    f = tmp_path / "real.py"
    f.write_text("alpha\nbeta\n")
    files = [
        {
            "path": "real.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [{"start_line": 1, "end_line": 2, "content": ["alpha", "beta"]}],
        }
    ]
    assert (
        verify_diff_capture(
            {"base_ref": "x", "round": 1, "files": files},
            repo_root=tmp_path,
        )
        == []
    )


def test_absolute_path_flagged_as_invalid_path():
    # A payload entry with an absolute path is flagged without reading the file.
    files = [
        {
            "path": "/etc/passwd",
            "side": "new",
            "renamed_from": None,
            "hunks": [{"start_line": 1, "end_line": 1, "content": ["root:x:0:0"]}],
        }
    ]
    out = verify_diff_capture(_payload(files), _reader({}))
    assert len(out) == 1
    assert out[0]["reason"] == "invalid-path"
    assert out[0]["path"] == "/etc/passwd"


def test_dotdot_path_flagged_as_invalid_path():
    # A payload entry with '..' traversal is flagged without reading the file.
    files = [
        {
            "path": "../../etc/shadow",
            "side": "new",
            "renamed_from": None,
            "hunks": [{"start_line": 1, "end_line": 1, "content": ["secret"]}],
        }
    ]
    out = verify_diff_capture(_payload(files), _reader({}))
    assert len(out) == 1
    assert out[0]["reason"] == "invalid-path"


def test_zero_start_line_flagged_as_invalid_start_line():
    # start_line=0 produces begin=-1; the guard must catch this before slicing.
    files = [
        {
            "path": "src/foo.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [{"start_line": 0, "end_line": 0, "content": ["line"]}],
        }
    ]
    tree = {"src/foo.py": ["line"]}
    out = verify_diff_capture(_payload(files), _reader(tree))
    assert len(out) == 1
    assert out[0]["reason"] == "invalid-start-line"


def test_content_mismatch_detail_is_truncated():
    # The mismatch detail must not embed unbounded raw content (secret exposure risk).
    long_line = "x" * 200
    files = [
        {
            "path": "src/foo.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [{"start_line": 1, "end_line": 1, "content": [long_line]}],
        }
    ]
    tree = {"src/foo.py": ["y" * 200]}
    out = verify_diff_capture(_payload(files), _reader(tree))
    assert len(out) == 1
    assert out[0]["reason"] == "content-mismatch"
    # Detail must not contain the full 200-char string on either side.
    assert long_line not in out[0]["detail"]


def test_missing_start_line_flagged_as_invalid_start_line():
    # A hunk that has content but no start_line key must not raise KeyError.
    files = [
        {
            "path": "src/foo.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [{"end_line": 1, "content": ["x"]}],
        }
    ]
    tree = {"src/foo.py": ["x"]}
    out = verify_diff_capture(_payload(files), _reader(tree))
    assert len(out) == 1
    assert out[0]["reason"] == "invalid-start-line"
    assert "missing" in out[0]["detail"]


def test_mirror_truncation_missing_start_line_does_not_raise():
    # Mirror-truncation block uses .get("start_line") — must not raise when absent.
    # A hunk without start_line is flagged by the main loop before reaching the
    # mirror-truncation check, so this verifies the guard prevents a latent crash
    # if the loop logic ever changes.
    files = [
        {
            "path": "new_file.py",
            "side": "new",
            "renamed_from": None,
            "new_file": True,
            "hunks": [{"end_line": 3, "content": ["a", "b", "c"]}],
        }
    ]
    tree = {"new_file.py": ["a", "b", "c", "d", "e"]}
    out = verify_diff_capture(_payload(files), _reader(tree))
    # Must return a list (not raise); hunk without start_line → invalid-start-line
    assert isinstance(out, list)
    assert len(out) == 1
    assert out[0]["reason"] == "invalid-start-line"


def _file(path, content, new_file=False):
    return {
        "path": path,
        "side": "new",
        "renamed_from": None,
        "new_file": new_file,
        "hunks": [{"start_line": 1, "end_line": len(content), "content": content}],
    }


def _verify(tmp_path, *files):
    return verify_diff_capture(_payload(list(files)), repo_root=tmp_path)


def test_symlink_compared_by_target(tmp_path):
    (tmp_path / "real.py").write_text("x\n")
    os.symlink("real.py", tmp_path / "link")
    assert _verify(tmp_path, _file("link", ["real.py"], new_file=True)) == []


def test_retargeted_symlink_compared_by_target(tmp_path):
    (tmp_path / "other.py").write_text("x\ny\n")
    os.symlink("other.py", tmp_path / "link")
    assert _verify(tmp_path, _file("link", ["other.py"])) == []


def test_dangling_symlink_does_not_diverge(tmp_path):
    os.symlink("missing.py", tmp_path / "link")
    assert _verify(tmp_path, _file("link", ["missing.py"], new_file=True)) == []


@pytest.mark.parametrize(
    "raw,lines",
    [
        (b"a\x0cb\nc\n", ["a\x0cb", "c"]),
        ("a\u2028b\nc\n".encode(), ["a\u2028b", "c"]),
        (b"a\rb\nc\n", ["a\rb", "c"]),
        (b"a\r\nb\r\n", ["a\r", "b\r"]),
        (b"a\nb", ["a", "b"]),
        (b"\xff\xfe\n", ["\ufffd\ufffd"]),
    ],
)
def test_reader_splits_on_newline_only(tmp_path, raw, lines):
    (tmp_path / "f.py").write_bytes(raw)
    assert _verify(tmp_path, _file("f.py", lines, new_file=True)) == []


def test_reader_empty_file_has_no_lines(tmp_path):
    from _capture_utils import _make_default_reader

    (tmp_path / "e.py").write_bytes(b"")
    assert _make_default_reader(tmp_path)("e.py") == []


def test_reader_rejects_paths_resolving_outside_root(tmp_path):
    from _capture_utils import _make_default_reader

    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.py").write_text("s\n")
    os.symlink(outside, root / "dirlink")
    os.symlink("../outside/secret.py", root / "escape")
    read = _make_default_reader(root, symlink_as_target=True)
    for path in ("../outside/secret.py", "dirlink/secret.py", "dirlink/x"):
        with pytest.raises(ValueError):
            read(path)
    assert read("escape") == ["../outside/secret.py"]
    with pytest.raises(ValueError):
        _make_default_reader(root)("escape")
