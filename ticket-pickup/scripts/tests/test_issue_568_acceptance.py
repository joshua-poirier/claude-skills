from pathlib import Path

import pytest
from web_check import gate, overall_token, record

SKILL = Path(".claude/skills/web-check/SKILL.md")


def shell(responses):
    calls: list[list[str]] = []

    def run(cmd):
        calls.append(cmd)
        for prefix, value in responses.items():
            if tuple(cmd[: len(prefix)]) == prefix:
                if isinstance(value, Exception):
                    raise value
                return value
        raise AssertionError(f"unexpected command {cmd}")

    run.calls = calls
    return run


LABELS = ("gh", "issue", "view")
DIFF = ("git", "-c")
VIEW = ("gh", "pr", "view")
EDIT = ("gh", "pr", "edit")


def table(*rows, header="| Step | Result |"):
    return "\n".join([header, "|---|---|", *rows]) + "\n"


@pytest.fixture
def cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


def with_skill():
    SKILL.parent.mkdir(parents=True)
    SKILL.write_text("x")


def run_gate(sh, skip=False):
    return gate(1, "o/r", "main", skip, sh)


def test_gate_reasons_warning_and_git_failure(cwd):
    """covers test_web_check.py covering each gate reason, label fail-open
    warning, git failure"""
    assert run_gate(shell({}), skip=True)["reason"] == "--skip-web-check"

    out = run_gate(shell({LABELS: "needs-desktop-check\n"}))
    assert (out["run"], out["reason"]) == (False, "ticket has needs-desktop-check")

    out = run_gate(shell({LABELS: ""}))
    assert (out["run"], out["reason"]) == (False, "no web-check skill in this repo")

    with_skill()
    out = run_gate(shell({LABELS: "", DIFF: "docs/a.md\0"}))
    assert (out["run"], out["reason"]) == (False, "no UI files in the diff")

    out = run_gate(shell({LABELS: "", DIFF: "frontend/apps/web/src/a.tsx\0"}))
    assert (out["run"], out["reason"], out["warning"]) == (True, None, None)

    out = run_gate(
        shell({LABELS: RuntimeError("x"), DIFF: "frontend/packages/ui/a.ts\0"})
    )
    assert out["run"] is True
    assert out["warning"] == "label lookup failed; checking anyway."

    out = run_gate(shell({LABELS: "", DIFF: RuntimeError("x")}))
    assert (out["run"], out["reason"]) == (False, None)
    assert out["warning"] == "web check failed; continuing."


@pytest.mark.parametrize(
    "rows,header,expected",
    [
        (["| a | PASS |", "| b | FAIL |", "| c | UNSURE |"], "| S | Result |", "FAIL"),
        (["| a | PASS |", "| b | NOT RUN |"], "| S | Result |", "PASS"),
        (["| a | PASS |", "| b | UNSURE |"], "| S | Result |", "UNSURE"),
        (["| a | pass |"], "| S | Result |", "UNSURE"),
        (["| a | PASS |"], "| S | Outcome |", "UNSURE"),
    ],
)
def test_token_rules(rows, header, expected):
    """covers Token tests: any FAIL, PASS+NOT RUN, PASS+UNSURE, lower-case
    pass, no Result column"""
    assert overall_token(table(*rows, header=header))[0] == expected


def test_existing_section_replaced_not_duplicated(cwd):
    """covers existing ## Web check section is replaced, surrounding text
    preserved byte-for-byte"""
    before = "# Title\n\nintro  text\n\n"
    after = "## Notes\n\nkeep this\n"
    body = (
        before + "## Web check\n\n| Step | Result |\n|---|---|\n| old | FAIL |\n\n"
        "Overall: FAIL\n\n" + after
    )
    (cwd / "t.md").write_text(table("| new | PASS |"))
    sh = shell({VIEW: body, EDIT: ""})
    out = record(str(cwd / "t.md"), sh)
    written = (cwd / ".context/pr-body.md").read_text()
    assert out["pr_body_updated"] is True
    assert written.count("## Web check") == 1
    assert written.startswith(before)
    assert after in written
    assert "old" not in written
    assert "| new | PASS |" in written


def test_empty_body_no_edit(cwd):
    """covers empty fetched body results in no gh pr edit call and
    pr_body_updated false"""
    (cwd / "t.md").write_text(table("| a | PASS |"))
    sh = shell({VIEW: "  \n"})
    out = record(str(cwd / "t.md"), sh)
    assert out["pr_body_updated"] is False
    assert not any(tuple(c[:3]) == EDIT for c in sh.calls)


def test_script_tags_and_link_targets_not_written(cwd):
    """covers <script> tags and link targets from the table do not appear
    in written body"""
    (cwd / "t.md").write_text(
        table("| <script>alert(1)</script>shot [see](https://evil.example/x) | PASS |")
    )
    record(str(cwd / "t.md"), shell({VIEW: "body\n", EDIT: ""}))
    written = (cwd / ".context/pr-body.md").read_text()
    assert "<script>" not in written
    assert "evil.example" not in written
    assert "see" in written
