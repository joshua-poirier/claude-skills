import pytest
from verify_architecture_docs import verify_architecture_docs


def reader_from(files: dict[str, str]):
    def _read(path: str) -> list[str]:
        if path not in files:
            raise FileNotFoundError(path)
        return files[path].splitlines()

    return _read


def test_clean_roundtrip_no_divergence_no_change():
    docs = [{"path": "docs/architecture/README.md", "content": "line1\nline2\nline3"}]
    files = {"docs/architecture/README.md": "line1\nline2\nline3"}
    out = verify_architecture_docs(docs, read_file=reader_from(files))
    assert out["report"] == []
    assert out["architecture_docs"][0]["content"] == "line1\nline2\nline3"
    assert "content_integrity" not in out["architecture_docs"][0]


def test_trailing_whitespace_and_crlf_not_a_divergence():
    docs = [{"path": "docs/architecture/a.md", "content": "line1   \nline2"}]
    files = {"docs/architecture/a.md": "line1\nline2"}
    out = verify_architecture_docs(docs, read_file=reader_from(files))
    assert out["report"] == []
    # faithful-after-normalize: content left untouched
    assert out["architecture_docs"][0]["content"] == "line1   \nline2"


def test_content_mismatch_is_repaired_from_disk():
    # assembled doc substitutes a line (the AR-002 phantom-duplicate shape):
    # equal length, content differs
    docs = [
        {
            "path": "docs/architecture/README.md",
            "content": "ADR-0019\nADR-0019\nADR-0020",
        }
    ]
    files = {"docs/architecture/README.md": "ADR-0019\nADR-0020\nADR-0021"}
    out = verify_architecture_docs(docs, read_file=reader_from(files))
    rec = out["report"][0]
    assert rec["path"] == "docs/architecture/README.md"
    # equal length → content-mismatch, not line-count-mismatch
    assert rec["reason"] == "content-mismatch"
    assert rec["repaired"] is True
    assert out["architecture_docs"][0]["content"] == "ADR-0019\nADR-0020\nADR-0021"
    assert out["architecture_docs"][0]["content_integrity"] == "repaired"


def test_line_count_mismatch_is_repaired_from_disk():
    # assembled doc has a different number of lines than disk
    docs = [{"path": "docs/architecture/README.md", "content": "ADR-0019\nADR-0020"}]
    files = {"docs/architecture/README.md": "ADR-0019\nADR-0020\nADR-0021"}
    out = verify_architecture_docs(docs, read_file=reader_from(files))
    rec = out["report"][0]
    assert rec["path"] == "docs/architecture/README.md"
    assert rec["reason"] == "line-count-mismatch"
    assert rec["repaired"] is True
    assert out["architecture_docs"][0]["content"] == "ADR-0019\nADR-0020\nADR-0021"
    assert out["architecture_docs"][0]["content_integrity"] == "repaired"


def test_single_line_content_mismatch_repaired():
    docs = [{"path": "docs/a.md", "content": "alpha\nWRONG\ngamma"}]
    files = {"docs/a.md": "alpha\nbeta\ngamma"}
    out = verify_architecture_docs(docs, read_file=reader_from(files))
    assert out["report"][0]["reason"] == "content-mismatch"
    assert out["architecture_docs"][0]["content"] == "alpha\nbeta\ngamma"


def test_file_absent_flags_suspect_no_repair():
    docs = [{"path": "docs/gone.md", "content": "whatever"}]
    out = verify_architecture_docs(docs, read_file=reader_from({}))
    rec = out["report"][0]
    assert rec["reason"] == "file-absent"
    assert rec["repaired"] is False
    assert out["architecture_docs"][0]["content"] == "whatever"  # unchanged
    assert out["architecture_docs"][0]["content_integrity"] == "suspect"


def test_unreadable_flags_suspect():
    def reader(_path):
        raise UnicodeDecodeError("utf-8", b"", 0, 1, "bad byte")

    docs = [{"path": "docs/bin.md", "content": "x"}]
    out = verify_architecture_docs(docs, read_file=reader)
    assert out["report"][0]["reason"] == "unreadable"
    assert out["architecture_docs"][0]["content_integrity"] == "suspect"


@pytest.mark.parametrize("bad", ["/etc/passwd", "../secrets.md", "docs/../../x.md"])
def test_path_traversal_flags_suspect(bad):
    docs = [{"path": bad, "content": "x"}]
    out = verify_architecture_docs(docs, read_file=reader_from({bad: "x"}))
    assert out["report"][0]["reason"] == "invalid-path"
    assert out["architecture_docs"][0]["content_integrity"] == "suspect"


def test_missing_path_flags_suspect():
    docs = [{"content": "x"}]
    out = verify_architecture_docs(docs, read_file=reader_from({}))
    assert out["report"][0]["reason"] == "invalid-path"
    assert out["architecture_docs"][0]["content_integrity"] == "suspect"


def test_empty_and_none_inputs():
    assert verify_architecture_docs([], read_file=reader_from({})) == {
        "architecture_docs": [],
        "report": [],
    }
    assert verify_architecture_docs(None, read_file=reader_from({})) == {
        "architecture_docs": [],
        "report": [],
    }


def test_empty_content_against_nonempty_disk_is_repaired():
    # LLM content-drop: content='' while disk is non-empty → line-count-mismatch
    docs = [{"path": "docs/a.md", "content": ""}]
    files = {"docs/a.md": "line1\nline2"}
    out = verify_architecture_docs(docs, read_file=reader_from(files))
    rec = out["report"][0]
    assert rec["reason"] == "line-count-mismatch"
    assert rec["repaired"] is True
    assert out["architecture_docs"][0]["content"] == "line1\nline2"
    assert out["architecture_docs"][0]["content_integrity"] == "repaired"


def test_caller_input_not_mutated():
    docs = [{"path": "docs/a.md", "content": "WRONG"}]
    files = {"docs/a.md": "right"}
    verify_architecture_docs(docs, read_file=reader_from(files))
    assert docs[0]["content"] == "WRONG"  # original untouched


def test_mixed_docs_one_repaired_one_clean_one_suspect():
    docs = [
        {"path": "docs/clean.md", "content": "ok"},
        {"path": "docs/mangled.md", "content": "bad\nbad"},
        {"path": "docs/gone.md", "content": "?"},
    ]
    files = {"docs/clean.md": "ok", "docs/mangled.md": "good"}
    out = verify_architecture_docs(docs, read_file=reader_from(files))
    reasons = {r["path"]: r["reason"] for r in out["report"]}
    assert "docs/clean.md" not in reasons
    assert reasons["docs/mangled.md"] == "line-count-mismatch"
    assert reasons["docs/gone.md"] == "file-absent"
    assert out["architecture_docs"][1]["content"] == "good"
    assert out["architecture_docs"][2]["content_integrity"] == "suspect"


# Real-filesystem integration tests — no injected reader. Intentionally retained
# as the single end-to-end exercise of the default-reader wiring (_make_default_reader
# from _capture_utils) through verify_architecture_docs, including the symlink-escape
# defence.


def test_default_reader_against_tmp_repo(tmp_path):
    d = tmp_path / "docs" / "architecture"
    d.mkdir(parents=True)
    (d / "README.md").write_text("real-line-1\nreal-line-2\n", encoding="utf-8")
    docs = [{"path": "docs/architecture/README.md", "content": "real-line-1\nMANGLED"}]
    out = verify_architecture_docs(docs, repo_root=tmp_path)
    assert out["report"][0]["repaired"] is True
    assert out["architecture_docs"][0]["content"] == "real-line-1\nreal-line-2"
    assert out["architecture_docs"][0]["content_integrity"] == "repaired"


def test_symlink_escape_via_default_reader(tmp_path):
    # Symlink resolving outside repo_root; default reader raises ValueError → suspect
    outside = tmp_path.parent / "outside.md"
    outside.write_text("secret", encoding="utf-8")
    target_dir = tmp_path / "docs"
    target_dir.mkdir()
    link = target_dir / "escape.md"
    link.symlink_to(outside)
    docs = [{"path": "docs/escape.md", "content": "anything"}]
    out = verify_architecture_docs(docs, repo_root=tmp_path)
    # default reader's resolve() guard catches the symlink escape
    assert out["report"][0]["reason"] == "invalid-path"
    assert out["architecture_docs"][0]["content_integrity"] == "suspect"


def test_content_mismatch_detail_is_truncated():
    # The detail field embeds _truncate()'d line content; a long mismatched line
    # must NOT leak verbatim into the report (mirrors the verify_diff_capture test).
    long_line = "SECRET-" + "x" * 300
    docs = [{"path": "docs/a.md", "content": long_line}]
    files = {"docs/a.md": "y" * 307}
    out = verify_architecture_docs(docs, read_file=reader_from(files))
    detail = out["report"][0]["detail"]
    assert long_line not in detail
    assert len(detail) < 200


def test_backslash_path_flags_suspect_no_read():
    # On POSIX a backslash is a valid filename byte, so the explicit guard (not
    # the '..' parts check) must reject it before any reader is invoked.
    sentinel = {"hit": False}

    def reader(_path):
        sentinel["hit"] = True
        return ["should-not-be-read"]

    docs = [{"path": "docs\\..\\secret.md", "content": "x"}]
    out = verify_architecture_docs(docs, read_file=reader)
    assert out["report"][0]["reason"] == "invalid-path"
    assert out["architecture_docs"][0]["content_integrity"] == "suspect"
    assert sentinel["hit"] is False  # guard fired before the reader ran
