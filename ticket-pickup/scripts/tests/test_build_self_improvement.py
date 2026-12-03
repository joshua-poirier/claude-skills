import json
import subprocess
from datetime import UTC, datetime

import build_self_improvement as bsi
import pytest

NOW = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)
NO_PR = (
    "Self-improvement context: no open PR found for this branch — skipping collation.\n"
)


@pytest.fixture(autouse=True)
def _no_subprocess(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("subprocess.run reached")

    monkeypatch.setattr(subprocess, "run", boom)


class FakeShell:
    def __init__(self, pr=None, inline="[]"):
        self.pr = pr
        self.inline = inline

    def __call__(self, cmd):
        if cmd[:3] == ["gh", "pr", "view"]:
            out = self.pr
        elif cmd[:2] == ["gh", "api"]:
            assert cmd[-1] == "repos/{owner}/{repo}/pulls/7/comments"
            out = self.inline
        else:
            raise AssertionError(f"unexpected command {cmd}")
        if isinstance(out, Exception):
            raise out
        return out


def pr_json(comments=(), reviews=()):
    return json.dumps(
        {
            "number": 7,
            "url": "https://example.test/pr/7",
            "comments": list(comments),
            "reviews": list(reviews),
        }
    )


def run(tmp_path, pr, inline="[]"):
    out = tmp_path / "si.md"
    result = bsi.build(str(out), FakeShell(pr, inline), now=NOW)
    return result, out.read_text(encoding="utf-8")


def section_json(text, name):
    head = f"## {name}\n```json\n"
    start = text.index(head) + len(head)
    return json.loads(text[start : text.index("\n```", start)])


def comment(i, body="b", login="alice"):
    return {
        "author": {"login": login},
        "body": body,
        "createdAt": f"2026-01-01T00:00:{i:02d}Z",
    }


def test_no_pr_marker(tmp_path):
    err = RuntimeError('... no pull requests found for branch "x"')
    result, text = run(tmp_path, err)
    assert text == NO_PR
    assert result["status"] == "skipped"


def test_other_failure_marker(tmp_path):
    result, text = run(tmp_path, RuntimeError("HTTP 401\nbad credentials"))
    assert text.count("\n") == 1
    assert text.startswith("Self-improvement context: PR fetch failed — ")
    assert text.endswith(" — skipping collation.\n")
    assert "HTTP 401" in text
    assert result["status"] == "skipped"


def test_inline_failure_empty_list(tmp_path):
    result, text = run(tmp_path, pr_json(), RuntimeError("boom"))
    assert result["status"] == "written"
    assert result["reason"] is None
    assert "## PR Record" in text
    assert "## Copilot Record\nCopilot: (none)" in text


def test_paginated_inline_arrays_are_concatenated(tmp_path):
    def c(n):
        return {
            "user": {"login": "Copilot"},
            "body": n,
            "created_at": "2026-01-01T00:00:00Z",
        }

    inline = json.dumps([c("a")]) + "\n" + json.dumps([c("b")])
    _, text = run(tmp_path, pr_json(), inline)
    bodies = [e["body"] for e in section_json(text, "Copilot Record")["inline"]]
    assert sorted(bodies) == ["a", "b"]


def test_45_comments_capped_with_note(tmp_path):
    _, text = run(tmp_path, pr_json([comment(i) for i in range(45)]))
    comments = section_json(text, "PR Record")["comments"]
    assert len(comments) == 40
    assert comments[0]["createdAt"] == "2026-01-01T00:00:44Z"
    assert "PR Record: showing 40 most-recent of 45 comments (5 omitted)." in text


def test_null_user_inline(tmp_path):
    inline = json.dumps(
        [{"user": None, "body": "x", "created_at": "2026-01-01T00:00:00Z"}]
    )
    pr = pr_json([{"author": None, "body": "y", "createdAt": "2026-01-01T00:00:00Z"}])
    result, _ = run(tmp_path, pr, inline)
    assert result["status"] == "written"


def test_copilot_none(tmp_path):
    _, text = run(tmp_path, pr_json([comment(1)]))
    assert "## Copilot Record\nCopilot: (none)" in text


def test_copilot_filter_case_insensitive(tmp_path):
    pr = pr_json([comment(1, "pr-side", "Copilot"), comment(2, "human")])
    inline = json.dumps(
        [
            {
                "user": {"login": "copilot-pull-request-reviewer[bot]"},
                "body": "in",
                "created_at": "2026-01-01T00:00:00Z",
            },
            {
                "user": {"login": "bob"},
                "body": "no",
                "created_at": "2026-01-01T00:00:00Z",
            },
        ]
    )
    _, text = run(tmp_path, pr, inline)
    rec = section_json(text, "Copilot Record")
    assert [e["body"] for e in rec["pr"]] == ["pr-side"]
    assert [e["body"] for e in rec["inline"]] == ["in"]


def test_byte_cap_placeholder(tmp_path):
    _, text = run(tmp_path, pr_json([comment(1, "x" * 200_001)]))
    assert "## PR Record\nPR Record omitted — content was " in text
    n = int(text.split("PR Record omitted — content was ")[1].split(" bytes")[0])
    assert n > 200_000
    assert "PR Record: showing" not in text


def test_secret_redacted(tmp_path):
    token = "ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"
    _, text = run(tmp_path, pr_json([comment(1, f"here {token} end")]))
    assert token not in text
    assert "[REDACTED]" in text


def test_redaction_error_omits_sections(tmp_path, monkeypatch):
    def boom(_):
        raise ValueError("nope")

    monkeypatch.setattr(bsi, "redact", boom)
    result, text = run(tmp_path, pr_json([comment(1, "secret text")]))
    assert result["redaction_failed"] is True
    assert result["status"] == "written"
    assert text.startswith("# Self-Improvement Context\n")
    assert "PR: https://example.test/pr/7" in text
    assert "## PR Record" not in text
    assert "## Copilot Record" not in text


@pytest.mark.parametrize(
    "raw",
    ['[{"a": 1}]\n[{"a": 2}]\n', '[{"a": 1}][{"a": 2}]'],
    ids=["newline", "adjacent"],
)
def test_paginated_arrays_whitespace(raw):
    assert bsi._load_arrays(raw) == [{"a": 1}, {"a": 2}]


def test_load_arrays_single():
    assert bsi._load_arrays('[{"a": 1}]') == [{"a": 1}]
    assert bsi._load_arrays("  \n") == []


def test_secret_in_json_escaped_and_multiline(tmp_path):
    key = "MIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy1tPf9Cnzj4p4WGeKLs1Pt8Qu"
    body = f"-----BEGIN RSA PRIVATE KEY-----\n{key}\n-----END RSA PRIVATE KEY-----"
    _, text = run(tmp_path, pr_json([comment(1, body)]))
    assert key not in text


def test_redaction_error_on_second_input(tmp_path, monkeypatch):
    real = bsi.redact
    seen = []

    def flaky(text):
        seen.append(text)
        if text == "RAWINLINE":
            raise ValueError("late failure")
        return real(text)

    monkeypatch.setattr(bsi, "redact", flaky)
    inline = json.dumps(
        [{"user": {"login": "x"}, "body": "RAWINLINE", "created_at": "z"}]
    )
    result, text = run(tmp_path, pr_json([comment(1, "RAWCOMMENT")]), inline)
    assert "RAWCOMMENT" in seen
    assert result["redaction_failed"] is True
    assert "## PR Record" not in text
    assert "## Copilot Record" not in text
    assert "RAWCOMMENT" not in text
    assert "RAWINLINE" not in text


def test_malformed_inline_json_is_empty(tmp_path):
    result, text = run(tmp_path, pr_json(), "not json")
    assert result["status"] == "written"
    assert result["redaction_failed"] is False
    assert "Copilot: (none)" in text


def test_notes_and_copilot_caps(tmp_path):
    pr = pr_json(
        [comment(i) for i in range(45)],
        [dict(comment(i), submittedAt=None) for i in range(45)],
    )
    _, text = run(tmp_path, pr)
    assert (
        "PR Record: showing 40 most-recent of 45 comments (5 omitted); "
        "showing 40 most-recent of 45 reviews (5 omitted)." in text
    )

    pr = pr_json([comment(i, login="copilot") for i in range(45)])
    inline = json.dumps(
        [
            {
                "user": {"login": "copilot"},
                "body": "i",
                "created_at": f"2026-01-01T00:00:{i:02d}Z",
            }
            for i in range(45)
        ]
    )
    _, text = run(tmp_path, pr, inline)
    assert (
        "Copilot Record: showing 40 most-recent of 45 PR-side Copilot items "
        "(5 omitted); "
        "showing 40 most-recent of 45 inline-side Copilot items (5 omitted)." in text
    )

    pr = pr_json([comment(1, "x" * 200_001, "copilot")])
    _, text = run(tmp_path, pr)
    assert "Copilot Record omitted — content was " in text
    assert "Copilot Record: showing" not in text


def test_non_ascii_body(tmp_path):
    big = "é" * 100_001
    assert len(big) < 200_000 < len(big.encode())
    _, text = run(tmp_path, pr_json([comment(1, big)]))
    assert "PR Record omitted" in text
    _, text = run(tmp_path, pr_json([comment(1, "café ✓")]))
    assert "café ✓" in text


def test_cap_matches_jq_ordering():
    a = {"createdAt": "", "id": "a"}
    b = {"createdAt": "", "id": "b"}
    c = {"id": "c", "created_at": "2026"}
    assert [e["id"] for e in bsi.cap([a, b, c])["kept"]] == ["c", "b", "a"]
    assert (
        bsi.cap([{"createdAt": None, "created_at": "1"}])["kept"][0]["created_at"]
        == "1"
    )


def test_main_prints_json_and_exit_code(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bsi, "_default_run_shell", FakeShell(pr_json(), "[]"))
    p = tmp_path / "si.md"
    assert bsi.main(["--out", str(p), "--base", "origin/main"]) == 0
    line = capsys.readouterr().out.strip()
    assert set(json.loads(line)) == {"status", "path", "redaction_failed", "reason"}

    assert bsi.main(["--out", str(tmp_path), "--base", "origin/main"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"


def test_inline_non_array_json_is_empty(tmp_path):
    result, text = run(tmp_path, pr_json(), '{"message": "Not Found"}')
    assert result["status"] == "written"
    assert "Copilot: (none)" in text


def test_inline_non_runtime_error_is_empty(tmp_path):
    result, _ = run(tmp_path, pr_json(), UnicodeDecodeError("utf-8", b"", 0, 1, "x"))
    assert result["status"] == "written"


def test_fetch_failure_marker_is_redacted(tmp_path):
    token = "ghp_" + "a" * 36
    result, text = run(tmp_path, RuntimeError(f"HTTP 401 token {token}"))
    assert result["status"] == "skipped"
    assert token not in text
    assert token not in result["reason"]


def test_refuses_to_write_through_symlink(tmp_path):
    target = tmp_path / "target.md"
    target.write_text("keep")
    link = tmp_path / "si.md"
    link.symlink_to(target)
    result = bsi.build(str(link), FakeShell(pr_json()), now=NOW)
    assert result["status"] == "failed"
    assert target.read_text() == "keep"


@pytest.mark.parametrize(
    "behaviour",
    [
        subprocess.TimeoutExpired(["gh"], 60),
        OSError("no gh"),
        subprocess.CompletedProcess(["gh"], 1, "", "boom"),
    ],
)
def test_default_run_shell_raises_runtime_error(monkeypatch, behaviour):
    def fake_run(*a, **k):
        if isinstance(behaviour, Exception):
            raise behaviour
        return behaviour

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(RuntimeError):
        bsi._default_run_shell(["gh", "pr", "view"])


def test_unredactable_error_text_is_withheld(tmp_path, monkeypatch):
    def boom(text):
        raise ValueError("redaction broke")

    monkeypatch.setattr(bsi, "redact", boom)
    token = "ghp_" + "b" * 36
    result, text = run(tmp_path, RuntimeError(f"HTTP 401 token {token}"))
    assert result["status"] == "skipped"
    assert token not in text and token not in result["reason"]
    assert "[error text withheld: redaction failed]" in text

    failed = bsi.build(str(tmp_path), FakeShell(RuntimeError(token)), now=NOW)
    assert failed["status"] == "failed"
    assert token not in failed["reason"]
    assert failed["reason"] == "[error text withheld: redaction failed]"
