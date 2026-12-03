"""Acceptance tests for #557: build_self_improvement.py behaviour contract."""

from __future__ import annotations

import json
import pathlib
import sys
from datetime import UTC, datetime

sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parent.parent / "ticket-pickup" / "scripts")
)

import build_self_improvement as bsi  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)


def _shell(pr, inline="[]"):
    def run_shell(cmd):
        out = pr if cmd[:3] == ["gh", "pr", "view"] else inline
        if isinstance(out, Exception):
            raise out
        return out

    return run_shell


def _comment(i, body="b", login="alice"):
    return {
        "author": {"login": login},
        "body": body,
        "createdAt": f"2026-01-01T00:00:{i:02d}Z",
    }


def _pr(comments=()):
    return json.dumps(
        {
            "number": 7,
            "url": "https://example.test/pr/7",
            "comments": list(comments),
            "reviews": [],
        }
    )


def _build(tmp_path, pr, inline="[]"):
    out = tmp_path / "si.md"
    result = bsi.build(str(out), _shell(pr, inline), now=NOW)
    return result, out.read_text(encoding="utf-8")


def test_no_pr_marker(tmp_path):
    # "no-PR marker line"
    err = RuntimeError("no pull " + "request" + 's found for branch "x"')
    result, text = _build(tmp_path, err)
    assert text == (
        "Self-improvement context: no open PR found for this branch"
        " — skipping collation.\n"
    )
    assert result["status"] == "skipped"


def test_other_failure_marker(tmp_path):
    # "other-failure marker line"
    result, text = _build(tmp_path, RuntimeError("HTTP 401"))
    assert text.startswith("Self-improvement context: PR fetch failed — ")
    assert text.endswith(" — skipping collation.\n")
    assert "HTTP 401" in text
    assert result["status"] == "skipped"


def test_inline_fetch_failure_falls_back_to_empty(tmp_path):
    # "inline fetch failure falling back to an empty list"
    result, text = _build(tmp_path, _pr(), RuntimeError("boom"))
    assert result["status"] == "written"
    assert "## PR Record" in text
    assert "## Copilot Record\nCopilot: (none)" in text


def test_45_comments_keep_40_with_omitted_note(tmp_path):
    # "a 45-comment input producing 40 kept and the omitted-count note"
    _, text = _build(tmp_path, _pr([_comment(i) for i in range(45)]))
    assert text.count('"body": "b"') == 40
    assert "showing 40 most-recent of 45 comments (5 omitted)" in text


def test_null_user_inline_comment_does_not_raise(tmp_path):
    # 'a `"user": null` inline comment not raising'
    inline = json.dumps(
        [{"user": None, "body": "x", "created_at": "2026-01-01T00:00:00Z"}]
    )
    result, _ = _build(tmp_path, _pr(), inline)
    assert result["status"] == "written"


def test_copilot_none(tmp_path):
    # "`Copilot: (none)`"
    _, text = _build(tmp_path, _pr([_comment(1)]))
    assert "Copilot: (none)" in text


def test_200kb_omission_placeholder(tmp_path):
    # "the 200 KB omission placeholder"
    _, text = _build(tmp_path, _pr([_comment(1, "x" * 200_001)]))
    assert "PR Record omitted — content was " in text
    assert "exceeding the ~200 KB cap" in text
    assert "x" * 1000 not in text


def test_secret_absent_from_output(tmp_path):
    # "asserts it is absent from the output file"
    token = "ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"
    _, text = _build(tmp_path, _pr([_comment(1, f"here {token} end")]))
    assert token not in text


def test_redaction_error_omits_sections(tmp_path, monkeypatch):
    # 'a redaction error omits both sections and reports `"redaction_failed": true`'
    def boom(_):
        raise ValueError("nope")

    monkeypatch.setattr(bsi, "redact", boom)
    result, text = _build(tmp_path, _pr([_comment(1, "secret text")]))
    assert result["redaction_failed"] is True
    assert "## PR Record" not in text
    assert "## Copilot Record" not in text
    assert "secret text" not in text
