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
