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


@pytest.fixture(autouse=True)
def _cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


STAT = " a.py | 1 +\n 1 file changed, 1 insertion(+)\n"


class FakeShell:
    def __init__(self, pr=None, inline="[]", stat=STAT, fetch=""):
        self.pr = pr
        self.inline = inline
        self.stat = stat
        self.fetch = fetch
        self.calls: list[list[str]] = []

    def __call__(self, cmd):
        self.calls.append(cmd)
        if cmd[:3] == ["gh", "pr", "view"]:
            out = self.pr
        elif cmd[:2] == ["gh", "api"]:
            assert cmd[-1] == "repos/{owner}/{repo}/pulls/7/comments"
            out = self.inline
        elif cmd[:2] == ["git", "fetch"]:
            out = self.fetch
        elif cmd[:2] == ["git", "diff"]:
            out = self.stat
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


def run_shell_too(tmp_path, pr, inline="[]", base="origin/main", **shell_kw):
    out = tmp_path / "si.md"
    shell = FakeShell(pr, inline, **shell_kw)
    result = bsi.build(str(out), shell, now=NOW, base=base)
    return result, out.read_text(encoding="utf-8"), shell


def run(tmp_path, pr, inline="[]"):
    result, text, _ = run_shell_too(tmp_path, pr, inline)
    return result, text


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
    mixed = [
        {"id": "a", "createdAt": "2026-01-01T00:00:00Z"},
        {"id": "b", "submittedAt": "2026-01-03T00:00:00Z"},
        {"id": "c", "created_at": "2026-01-02T00:00:00Z"},
    ]
    assert [e["id"] for e in bsi.cap(mixed)["kept"]] == ["b", "c", "a"]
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


PLAN = ".context/implementation-plan.md"
APR = ".adversarial-plan-review"
STALE = "Plan-review record: stale/missing — "
MISSING = STALE + ".adversarial-plan-review/run.json is missing or unreadable"
ABSENT = STALE + "its plan_path field is absent, or is not an absolute path"
GONE = STALE + "the plan_path file no longer exists on disk"
OTHER = STALE + "plan_path does not resolve to this run's plan"
SKIPPED = "Plan-review record: skipped-small — no ledger/verdicts (plan review skipped)"
REDACT_FAIL = STALE + "redaction failed: "
TOKEN = "ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"


def _put(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    path.write_text(content, encoding="utf-8")


def apr(root, run=None, ledger='{"issues": []}', verdicts=None, log=None, plan=True):
    if plan:
        _put(root / PLAN, "plan")
    if run is None:
        run = {
            "run_id": "r1",
            "plan_path": str(root / PLAN),
            "mode": "apply",
            "reviewers": ["triage"],
        }
    _put(root / APR / "run.json", run)
    if ledger is not None:
        _put(root / APR / "ledger.json", ledger)
    if verdicts is not None:
        _put(root / APR / "verdicts-round-1.json", verdicts)
    if log is not None:
        _put(root / "adversarial-plan-review-log" / "r1.json", log)


def section(text, name):
    start = text.index(f"## {name}\n")
    end = text.find("\n## ", start)
    return text[start:] if end == -1 else text[start:end]


def plan_section(tmp_path):
    result, text = run(tmp_path, pr_json())
    return result, section(text, "Plan-Review Record")


def _missing(root):
    apr(root)
    (root / APR / "run.json").unlink()


def _relative(root):
    apr(root, run={"run_id": "r1", "plan_path": PLAN})


def _no_plan_path(root):
    apr(root, run={"run_id": "r1"})


def _plan_gone(root):
    apr(root, plan=False)


def _other_plan(root):
    _put(root / "other.md", "x")
    apr(root, run={"run_id": "r1", "plan_path": str(root / "other.md")})


@pytest.mark.parametrize(
    ("setup", "marker"),
    [
        (_missing, MISSING),
        (lambda root: apr(root, run="{"), MISSING),
        (_no_plan_path, ABSENT),
        (_relative, ABSENT),
        (_plan_gone, GONE),
        (_other_plan, OTHER),
    ],
    ids=["missing", "invalid", "absent", "relative", "gone", "other"],
)
def test_stale_state_marker(tmp_path, setup, marker):
    setup(tmp_path)
    _, sec = plan_section(tmp_path)
    assert sec == f"## Plan-Review Record\n{marker}\n"


def test_malformed_run_json_types(tmp_path):
    apr(tmp_path, run="[]")
    result, sec = plan_section(tmp_path)
    assert sec == f"## Plan-Review Record\n{MISSING}\n"
    assert result["status"] == "written"

    apr(tmp_path, run={"run_id": "r1", "plan_path": 5})
    result, sec = plan_section(tmp_path)
    assert sec == f"## Plan-Review Record\n{ABSENT}\n"
    assert result["status"] == "written"

    apr(tmp_path, run={"run_id": "a\x00b", "plan_path": str(tmp_path / PLAN)})
    result, sec = plan_section(tmp_path)
    assert "### run.json summary" in sec
    assert result["status"] == "written"


def test_skipped_small(tmp_path):
    apr(tmp_path, log={"outcome": "skipped-small"})
    _, sec = plan_section(tmp_path)
    assert sec == f"## Plan-Review Record\n{SKIPPED}\n"


@pytest.mark.parametrize("log", [None, "nope", "[]", '{"outcome": 5}'])
def test_missing_or_bad_log_falls_through(tmp_path, log):
    apr(tmp_path, log=log)
    result, sec = plan_section(tmp_path)
    assert "### run.json summary" in sec
    assert result["status"] == "written"


def test_run_id_with_separator_falls_through(tmp_path):
    (tmp_path / "adversarial-plan-review-log").mkdir()
    _put(tmp_path / "x.json", {"outcome": "skipped-small"})
    apr(tmp_path, run={"run_id": "../x", "plan_path": str(tmp_path / PLAN)})
    _, sec = plan_section(tmp_path)
    assert "### run.json summary" in sec


def test_run_json_summary_four_fields(tmp_path):
    run_json = {
        "run_id": "r1",
        "plan_path": str(tmp_path / PLAN),
        "mode": "apply",
        "reviewers": ["triage"],
        "secret_extra": "s",
    }
    apr(tmp_path, run=run_json)
    _, sec = plan_section(tmp_path)
    head = "### run.json summary\n```json\n"
    start = sec.index(head) + len(head)
    summary = json.loads(sec[start : sec.index("\n```", start)])
    del run_json["secret_extra"]
    assert summary == run_json


def test_run_json_summary_and_stat_redacted(tmp_path):
    apr(
        tmp_path,
        run={"run_id": "r1", "plan_path": str(tmp_path / PLAN), "mode": TOKEN},
    )
    _, text, _ = run_shell_too(tmp_path, pr_json(), stat=f" {TOKEN}.py | 1 +\n")
    assert TOKEN not in text
    assert "[REDACTED]" in section(text, "Plan-Review Record")
    assert "[REDACTED]" in section(text, "Implementation Record")


def test_missing_verdicts_not_present_and_ledger_unchanged(tmp_path):
    apr(tmp_path)
    before = (tmp_path / APR / "ledger.json").read_bytes()
    _, sec = plan_section(tmp_path)
    assert (
        "### verdicts-round-1.json\n"
        "verdicts-round-1.json not present — no findings were curated this run."
    ) in sec
    assert (tmp_path / APR / "ledger.json").read_bytes() == before


def test_ledger_and_verdicts_redacted_sources_untouched(tmp_path):
    entry = [{"excerpt": f"use {TOKEN} here"}]
    apr(tmp_path, ledger={"issues": entry}, verdicts={"verdicts": entry})
    sources = [tmp_path / APR / n for n in ("ledger.json", "verdicts-round-1.json")]
    before = [p.read_bytes() for p in sources]
    _, text = run(tmp_path, pr_json())
    assert TOKEN not in text
    sec = section(text, "Plan-Review Record")
    assert sec.count("[REDACTED]") == 2
    assert "### ledger.json\n```json\n" in sec
    assert "### verdicts-round-1.json\n```json\n" in sec
    assert [p.read_bytes() for p in sources] == before


def test_missing_ledger_is_redaction_failure(tmp_path):
    apr(tmp_path, ledger=None)
    _, sec = plan_section(tmp_path)
    heading, line, end = sec.split("\n")
    assert (heading, end) == ("## Plan-Review Record", "")
    assert line.startswith(REDACT_FAIL)
    assert "### run.json summary" not in sec


@pytest.mark.parametrize("name", ["ledger.json", "verdicts-round-1.json"])
def test_symlinked_source_is_not_followed(tmp_path, name):
    apr(tmp_path)
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET-CONTENT")
    target = tmp_path / APR / name
    target.unlink(missing_ok=True)
    target.symlink_to(secret)
    _, sec = plan_section(tmp_path)
    assert "TOP-SECRET-CONTENT" not in sec
    assert sec.split("\n")[1].startswith(REDACT_FAIL)


def test_redact_raises(tmp_path, monkeypatch):
    def boom(_):
        raise ValueError("nope")

    monkeypatch.setattr(bsi, "redact", boom)
    apr(tmp_path)
    _, text = run(tmp_path, pr_json([comment(1)]))
    assert text.startswith("# Self-Improvement Context\n")
    headings = [ln for ln in text.splitlines() if ln.startswith("## ")]
    assert headings == ["## Plan-Review Record", "## Implementation Record"]
    assert section(text, "Plan-Review Record") == (
        f"## Plan-Review Record\n{REDACT_FAIL}[error text withheld: redaction failed]\n"
    )


@pytest.mark.parametrize("name", ["ledger.json", "verdicts-round-1.json"])
@pytest.mark.parametrize("big", ["x" * 200_001, "é" * 100_000], ids=["ascii", "utf8"])
def test_byte_cap(tmp_path, name, big):
    apr(tmp_path)
    _put(tmp_path / APR / name, {"excerpt": big})
    _, sec = plan_section(tmp_path)
    assert f"### {name}\n{name} omitted — content was " in sec


def test_bad_base_fails_without_commands(tmp_path, monkeypatch, capsys):
    shell = FakeShell(pr_json())
    monkeypatch.setattr(bsi, "_default_run_shell", shell)
    p = tmp_path / "si.md"
    assert bsi.main(["--out", str(p), "--base", "origin/--upload-pack=x"]) == 1
    printed = json.loads(capsys.readouterr().out)
    assert printed["status"] == "failed"
    assert "--upload-pack=x" in printed["reason"]
    assert shell.calls == []
    assert not p.exists()


def test_non_origin_base_skips_fetch(tmp_path):
    _, text, shell = run_shell_too(tmp_path, pr_json(), base="557-branch")
    assert not [c for c in shell.calls if c[:2] == ["git", "fetch"]]
    assert ["git", "diff", "557-branch...HEAD", "--stat"] in shell.calls
    sec = section(text, "Implementation Record")
    assert "Base branch: 557-branch\n" in sec
    assert f"```text\n{STAT}```\n" in sec


def test_origin_base_fetches_argv(tmp_path):
    _, _, shell = run_shell_too(tmp_path, pr_json())
    fetch = shell.calls.index(["git", "fetch", "origin", "--", "main"])
    assert fetch < shell.calls.index(["git", "diff", "origin/main...HEAD", "--stat"])


@pytest.mark.parametrize("which", ["stat", "fetch"])
def test_git_failure_marker_redacted_single_line(tmp_path, which):
    token = "ghp_" + "a" * 36
    err = RuntimeError(f"fatal:\nbad https://x:{token}@h")
    _, text, _ = run_shell_too(tmp_path, pr_json(), **{which: err})
    sec = section(text, "Implementation Record")
    head, base, marker, end = sec.split("\n")
    assert (head, base, end) == (
        "## Implementation Record",
        "Base branch: origin/main",
        "",
    )
    assert marker.startswith("Implementation record: git diff failed — fatal: bad ")
    assert token not in text


def fenced_stat(text):
    start = text.index("```text\n") + len("```text\n")
    end = text.index("\n```\n", start)
    return text[start:end], text[end + len("\n```\n") :]


def test_stat_truncated(tmp_path):
    stat = ("x" * 99 + "\n") * 2500
    _, text, _ = run_shell_too(tmp_path, pr_json(), stat=stat)
    content, after = fenced_stat(text)
    kept = content + "\n"
    assert len(kept.encode()) <= bsi.BYTE_CAP
    assert content.endswith("\n" + "x" * 99)
    n = len(stat) - len(kept)
    assert after == f"Implementation record: truncated — {n} bytes omitted.\n"


def test_stat_truncated_no_newline(tmp_path):
    stat = "x" * 250_000
    _, text, _ = run_shell_too(tmp_path, pr_json(), stat=stat)
    content, after = fenced_stat(text)
    assert content == "x" * bsi.BYTE_CAP
    n = len(stat) - bsi.BYTE_CAP
    assert after == f"Implementation record: truncated — {n} bytes omitted.\n"


def test_stat_truncated_multibyte(tmp_path):
    assert bsi.BYTE_CAP % 3 == 2
    stat = "€" * 70_000
    run_shell_too(tmp_path, pr_json(), stat=stat)
    text = (tmp_path / "si.md").read_bytes().decode("utf-8")
    content, after = fenced_stat(text)
    assert content == "€" * (bsi.BYTE_CAP // 3)
    n = len(stat.encode()) - len(content.encode())
    assert after == f"Implementation record: truncated — {n} bytes omitted.\n"


def test_healthy_heading_order(tmp_path):
    apr(tmp_path)
    _, text = run(tmp_path, pr_json())
    names = [
        "PR Record",
        "Copilot Record",
        "Plan-Review Record",
        "Implementation Record",
    ]
    idx = [text.index(f"## {n}\n") for n in names]
    assert idx == sorted(idx) and len(set(idx)) == 4
