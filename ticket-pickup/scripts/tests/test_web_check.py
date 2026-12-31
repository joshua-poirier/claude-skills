import json
import re
import subprocess

import pytest
import web_check
from web_check import gate, overall_token, record, splice_section, token

LABELS = ("gh", "issue", "view")
DIFF = ("git", "-c")
VIEW = ("gh", "pr", "view")
EDIT = ("gh", "pr", "edit")


def make_shell(responses):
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


def table(*rows, header="| Step | Result |"):
    return "\n".join([header, "|---|---|", *rows]) + "\n"


def skill(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / ".claude/skills/web-check/SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text("x")


def run_gate(shell):
    return gate(1, "o/r", "origin/main", run_shell=shell)


def test_gate_skip_flag():
    shell = make_shell({})
    out = gate(1, "o/r", "b", skip=True, run_shell=shell)
    assert out == {"run": False, "reason": "--skip-web-check", "warning": None}
    assert shell.calls == []


def test_gate_desktop_label():
    shell = make_shell({LABELS: "bug\nneeds-desktop-check\n"})
    out = run_gate(shell)
    assert out["reason"] == "ticket has needs-desktop-check"
    assert out["run"] is False


def test_gate_label_lookup_fails_open(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = run_gate(make_shell({LABELS: RuntimeError("boom")}))
    assert out == {
        "run": False,
        "reason": "no web-check skill in this repo",
        "warning": "label lookup failed; checking anyway.",
    }


def test_gate_no_skill(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = run_gate(make_shell({LABELS: ""}))
    assert out["reason"] == "no web-check skill in this repo"


def test_gate_no_ui_files(tmp_path, monkeypatch):
    skill(tmp_path, monkeypatch)
    out = run_gate(make_shell({LABELS: "", DIFF: "backend/x.py\n"}))
    assert out["reason"] == "no UI files in the diff"


@pytest.mark.parametrize(
    "path",
    [
        "frontend/apps/web/src/pages/ChatPage.test.tsx",
        "frontend/apps/web/src/a.spec.ts",
        "frontend/apps/web/src/__tests__/x.tsx",
        "frontend/apps/web/src/__snapshots__/a.test.tsx.snap",
    ],
)
def test_gate_ignores_test_files(tmp_path, monkeypatch, path):
    skill(tmp_path, monkeypatch)
    out = run_gate(make_shell({LABELS: "", DIFF: path + "\0"}))
    assert out["run"] is False
    assert out["reason"] == "no UI files in the diff"


def test_gate_test_file_plus_ui_file_runs(tmp_path, monkeypatch):
    skill(tmp_path, monkeypatch)
    diff = "frontend/apps/web/src/a.spec.ts\0frontend/packages/ui/button.tsx\0"
    assert run_gate(make_shell({LABELS: "", DIFF: diff}))["run"] is True


def ticket(tmp_path, text):
    path = tmp_path / ".context/ticket.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.mark.parametrize(
    "text",
    [
        "run /web-check against the chat page",
        "do a headless browser check",
        "do not skip /web-check",
        "don't skip the headless browser check",
    ],
)
def test_gate_runs_when_ticket_names_check(tmp_path, monkeypatch, text):
    skill(tmp_path, monkeypatch)
    ticket(tmp_path, text)
    out = run_gate(make_shell({LABELS: "", DIFF: "backend/x.py\n"}))
    assert out["run"] is True
    assert out["reason"] == "ticket names web check"


@pytest.mark.parametrize(
    "text",
    [
        "see .claude/skills/web-check/SKILL.md",
        "migrate off the headless browser library",
    ],
)
def test_gate_ticket_mention_that_is_not_a_request(tmp_path, monkeypatch, text):
    skill(tmp_path, monkeypatch)
    ticket(tmp_path, text)
    out = run_gate(make_shell({LABELS: "", DIFF: "backend/x.py\n"}))
    assert out["reason"] == "no UI files in the diff"


def test_gate_missing_ticket_file_uses_diff(tmp_path, monkeypatch):
    skill(tmp_path, monkeypatch)
    out = run_gate(make_shell({LABELS: "", DIFF: "backend/x.py\n"}))
    assert out["reason"] == "no UI files in the diff"


def test_gate_ticket_names_check_without_skill(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ticket(tmp_path, "run /web-check")
    out = run_gate(make_shell({LABELS: ""}))
    assert out["reason"] == "no web-check skill in this repo"


def test_gate_skip_flag_beats_ticket_text(tmp_path, monkeypatch):
    skill(tmp_path, monkeypatch)
    ticket(tmp_path, "run /web-check")
    out = gate(1, "o/r", "b", skip=True, run_shell=make_shell({}))
    assert out["reason"] == "--skip-web-check"


def test_gate_desktop_label_beats_ticket_text(tmp_path, monkeypatch):
    skill(tmp_path, monkeypatch)
    ticket(tmp_path, "run /web-check")
    out = run_gate(make_shell({LABELS: "needs-desktop-check\n"}))
    assert out["reason"] == "ticket has needs-desktop-check"


def test_gate_git_failure(tmp_path, monkeypatch):
    skill(tmp_path, monkeypatch)
    out = run_gate(make_shell({LABELS: "", DIFF: RuntimeError("bad")}))
    assert out == {
        "run": False,
        "reason": None,
        "warning": "web check failed; continuing.",
    }


def test_gate_runs_on_ui_change(tmp_path, monkeypatch):
    skill(tmp_path, monkeypatch)
    shell = make_shell({LABELS: "", DIFF: "frontend/packages/ui/button.tsx\n"})
    out = run_gate(shell)
    assert out == {"run": True, "reason": None, "warning": None}


def test_gate_keeps_label_warning_when_later_gate_fires(tmp_path, monkeypatch):
    skill(tmp_path, monkeypatch)
    out = run_gate(make_shell({LABELS: RuntimeError("x"), DIFF: "a.py\n"}))
    assert out["reason"] == "no UI files in the diff"
    assert out["warning"] == "label lookup failed; checking anyway."


def test_token_any_fail():
    assert overall_token(table("| a | PASS |", "| b | FAIL |"))[0] == "FAIL"


def test_token_pass_and_not_run():
    assert overall_token(table("| a | PASS |", "| b | NOT RUN |"))[0] == "PASS"


def test_token_pass_and_unsure():
    assert overall_token(table("| a | PASS |", "| b | UNSURE |"))[0] == "UNSURE"


def test_token_lowercase_pass():
    assert overall_token(table("| a | pass |"))[0] == "UNSURE"


def test_token_no_result_column():
    assert overall_token(table("| a | PASS |", header="| Step | Outcome |"))[0] == (
        "UNSURE"
    )


def test_token_only_not_run():
    assert overall_token(table("| a | NOT RUN |"))[0] == "UNSURE"


def test_failed_rows_listed():
    _, failed = overall_token(
        table("| a | PASS |", "| <b>b</b> [x](http://u) | FAIL |")
    )
    assert failed == ["| b x | FAIL |"]


def test_table_prose_only_unsure():
    assert overall_token("all good, no table") == ("UNSURE", [])


def test_table_empty_unsure():
    assert overall_token("") == ("UNSURE", [])


def test_last_result_table_used():
    text = (
        table("| a | FAIL |")
        + "\nprose\n\n"
        + table("| b | PASS |")
        + "\n"
        + table("| c | FAIL |", header="| Step | Other |")
    )
    assert overall_token(text) == ("PASS", [])


def test_ragged_row_unsure():
    assert overall_token(table("| a | PASS |", "| b |"))[0] == "UNSURE"


def test_table_without_separator_is_not_a_table():
    text = "| Step | Result |\n| a | FAIL |\n| b | PASS |\n"
    assert overall_token(text) == ("UNSURE", [])


def test_splice_ignores_heading_in_code_fence():
    body = "Summary\n\n```md\n## Web check\nex\n```\n\nnotes\n\n## Test plan\nrun\n"
    out = splice_section(body, "## Web check\n\nOverall: PASS\n")
    assert out == body + "\n## Web check\n\nOverall: PASS\n"


@pytest.mark.parametrize(
    "body",
    [
        "Intro\n\n````md\n```\n## Web check\n```\n````\n\nnotes\n\n## Test plan\nrun\n",
        "```\n~~~\n## Web check\nexample\n~~~\n```\n\nKeep me\n",
        "a ## Web check\nhuman text\n",
    ],
)
def test_splice_keeps_quoted_heading(body):
    out = splice_section(body, "## Web check\n\nOverall: PASS\n")
    assert out == body + "\n## Web check\n\nOverall: PASS\n"


def test_splice_inline_backticks_not_a_fence():
    section = "## Web check\n\nOverall: PASS\n"
    once = splice_section("```make test``` runs the suite.\n", section)
    assert splice_section(once, section) == once


def test_splice_indented_heading_ends_section():
    out = splice_section(
        "x\n\n## Web check\nold\n ## Other\nkeep\n", "## Web check\nnew\n"
    )
    assert out == "x\n\n ## Other\nkeep\n\n## Web check\nnew\n"


def test_splice_replaces_existing_section():
    body = "intro\n\n## Web check\nold\n\n## Other\ntail\n"
    out = splice_section(body, "## Web check\n\nOverall: PASS\n")
    assert out.startswith("intro\n\n")
    assert "## Other\ntail\n" in out
    assert out.count("## Web check") == 1
    assert "old" not in out
    assert out == "intro\n\n## Other\ntail\n\n## Web check\n\nOverall: PASS\n"


def test_splice_ignores_similar_headings():
    body = "## Web checks\na\n\n### Web check\nb\n"
    out = splice_section(body, "## Web check\n\nOverall: PASS\n")
    assert "## Web checks\na\n" in out
    assert "### Web check\nb\n" in out


def test_splice_crlf_body():
    body = "intro\r\n## Web check\r\nold\r\n## Other\r\ntail\r\n"
    out = splice_section(body, "## Web check\n\nOverall: PASS\n")
    assert out.count("## Web check") == 1
    assert out.startswith("intro\r\n## Other\r\ntail\r\n")
    assert "old" not in out


def test_splice_two_sections():
    body = "## Web check\na\n## Mid\nm\n## Web check\nb\n"
    out = splice_section(body, "## Web check\nnew\n")
    assert out.count("## Web check") == 1
    assert "a\n" not in out.replace("## Mid\nm\n", "")
    assert "## Mid\nm\n" in out
    assert out.endswith("## Web check\nnew\n")


@pytest.mark.parametrize("body", ["x\n\n## Web check\nold\n", "x\n\n## Web check\nold"])
def test_splice_section_at_end(body):
    out = splice_section(body, "## Web check\nnew\n")
    assert out.count("## Web check") == 1
    assert "old" not in out
    assert out.startswith("x\n")


def write_table(tmp_path, text):
    f = tmp_path / "t.md"
    f.write_text(text)
    return str(f)


def test_record_empty_body_no_edit(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shell = make_shell({VIEW: "  \n"})
    out = record(write_table(tmp_path, table("| a | PASS |")), shell)
    assert out["pr_body_updated"] is False
    assert not [c for c in shell.calls if tuple(c[:3]) == EDIT]


def test_record_fetch_failure_no_edit(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shell = make_shell({VIEW: RuntimeError("no pr")})
    out = record(write_table(tmp_path, table("| a | PASS |")), shell)
    assert out["pr_body_updated"] is False
    assert not [c for c in shell.calls if tuple(c[:3]) == EDIT]


def test_record_sanitises_table(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shell = make_shell({VIEW: "desc\n", EDIT: ""})
    text = table(
        "| <script>alert(1)</script> [report](https://evil.example/x) | PASS |"
    )
    out = record(write_table(tmp_path, text), shell)
    written = (tmp_path / ".context/pr-body.md").read_text()
    assert "<script>" not in written
    assert "https://evil.example" not in written
    assert "report" in written
    assert out == {"token": "PASS", "pr_body_updated": True, "failed_rows": []}
    assert shell.calls[-1] == ["gh", "pr", "edit", "--body-file", ".context/pr-body.md"]


def test_record_sanitises_leftovers(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shell = make_shell({VIEW: "desc\n", EDIT: ""})
    text = table(
        "| <img src=x onerror=y https://evil.example/y "
        "HTTPS://EVIL.example/z [ref text][1] | PASS |"
    )
    record(write_table(tmp_path, text), shell)
    written = (tmp_path / ".context/pr-body.md").read_text()
    assert "<" not in written
    assert "evil.example" not in written.lower()
    assert "ref text" in written


def test_record_edit_failure(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shell = make_shell({VIEW: "desc\n", EDIT: RuntimeError("no")})
    out = record(write_table(tmp_path, table("| a | PASS |")), shell)
    assert out["pr_body_updated"] is False


def test_record_failure_paths_report_on_stderr(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    f = write_table(tmp_path, table("| a | PASS |"))
    for responses in (
        {VIEW: RuntimeError("x")},
        {VIEW: " \n"},
        {VIEW: "d\n", EDIT: RuntimeError("x")},
    ):
        capsys.readouterr()
        record(f, make_shell(responses))
        err = capsys.readouterr().err
        assert len(err.strip().splitlines()) == 1


def test_main_record_reads_table_from_file(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    f = write_table(tmp_path, table("| a | PASS |"))
    shell = make_shell({VIEW: "desc\n", EDIT: ""})
    monkeypatch.setattr(web_check, "_default_run_shell", shell)
    assert web_check.main(["record", "--table-file", f]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"token": "PASS", "pr_body_updated": True, "failed_rows": []}


def test_main_gate_skip(capsys):
    argv = ["gate", "--ticket", "1", "--repo", "o/r", "--base", "b", "--skip"]
    assert web_check.main(argv) == 0
    assert json.loads(capsys.readouterr().out)["reason"] == "--skip-web-check"


def test_main_error_returns_1(capsys):
    assert web_check.main(["record", "--table-file", "/nonexistent"]) == 1
    assert "error" in json.loads(capsys.readouterr().out)


def test_main_error_message_truncated(monkeypatch, capsys):
    def boom(*_a, **_k):
        raise RuntimeError("x" * 500 + "\nsecret second line")

    monkeypatch.setattr(web_check, "record", boom)
    assert web_check.main(["record", "--table-file", "f"]) == 1
    err = json.loads(capsys.readouterr().out)["error"]
    assert "secret" not in err
    assert err == "RuntimeError: " + "x" * 200


def test_splice_idempotent():
    section = "## Web check\n\nOverall: PASS\n"
    for body in ("intro\n\n## Web check\nold\n\n## Other\ntail\n", "x\n", "x"):
        once = splice_section(body, section)
        assert splice_section(once, section) == once


@pytest.mark.parametrize(
    "body", ["Log:\n```\nTraceback\n  File x\n", "x\n\n## Web check\n```\nold\n"]
)
def test_splice_unclosed_fence_not_duplicated(body):
    section = "## Web check\n\nOverall: PASS\n"
    once = splice_section(body, section)
    assert once.count("## Web check") == 1
    assert splice_section(once, section) == once


@pytest.mark.parametrize("heading", ["##\tOther", "##"])
def test_splice_tab_or_bare_heading_ends_section(heading):
    out = splice_section(
        f"a\n## Web check\nold\n{heading}\nkeep\n", "## Web check\nnew\n"
    )
    assert out == f"a\n{heading}\nkeep\n\n## Web check\nnew\n"


def test_splice_level_one_heading_ends_section():
    body = "## Web check\nold\n# Footer\ntext\n"
    out = splice_section(body, "## Web check\nnew\n")
    assert out == "# Footer\ntext\n\n## Web check\nnew\n"


def test_splice_crlf_body_keeps_crlf_everywhere():
    body = "intro\r\n## Other\r\ntail\r\n"
    out = splice_section(body, "## Web check\n\nOverall: PASS\n")
    assert (
        out == "intro\r\n## Other\r\ntail\r\n\r\n## Web check\r\n\r\nOverall: PASS\r\n"
    )


def test_sanitise_nested_link_not_reassembled():
    token, failed = overall_token(
        table(
            "| [[x](a)](//evil.example/p) | FAIL |",
            "| [[y](a)](www.evil.example) | FAIL |",
        )
    )
    assert token == "FAIL"
    joined = "\n".join(failed)
    assert "evil.example" not in joined
    assert "](" not in joined


def test_sanitise_drops_target_of_link_with_bracketed_text():
    _, failed = overall_token(
        table(
            "| [a [b]](/attacker/repo) | FAIL |",
            "| ![a [b] c](mailto:x@evil.example) | FAIL |",
            "| [a [b]][ref] | FAIL |",
        )
    )
    joined = "\n".join(failed)
    assert "attacker" not in joined
    assert "evil.example" not in joined
    assert "](" not in joined and "][" not in joined


def test_sanitise_keeps_comparison_prose():
    _, failed = overall_token(table("| latency < 200ms and throughput > 10 | FAIL |"))
    assert "200ms and throughput" in failed[0]
    assert "<" not in failed[0] and ">" not in failed[0]


def test_gate_rejects_option_like_base(tmp_path, monkeypatch):
    skill(tmp_path, monkeypatch)
    shell = make_shell({LABELS: "", DIFF: "frontend/packages/ui/a.tsx\n"})
    with pytest.raises(ValueError):
        gate(1, "o/r", "--output=/tmp/x", run_shell=shell)
    assert not any(c[:2] == ["git", "-c"] for c in shell.calls)


def test_gate_keeps_label_warning_when_git_fails(tmp_path, monkeypatch):
    skill(tmp_path, monkeypatch)
    out = run_gate(make_shell({LABELS: RuntimeError("x"), DIFF: RuntimeError("y")}))
    assert out["run"] is False and out["reason"] is None
    assert "label lookup failed; checking anyway." in str(out["warning"])
    assert "web check failed; continuing." in str(out["warning"])


def test_splice_crlf_section_not_doubled():
    out = splice_section("intro\r\n", "## Web check\r\n\r\nOverall: PASS\r\n")
    assert "\r\r" not in out
    assert out == "intro\r\n\r\n## Web check\r\n\r\nOverall: PASS\r\n"


def test_splice_body_only_section():
    section = "## Web check\n\nOverall: PASS\n"
    assert splice_section("## Web check\nold\n", section) == section


def test_gate_diff_uses_unquoted_nul_paths(tmp_path, monkeypatch):
    skill(tmp_path, monkeypatch)
    shell = make_shell({LABELS: "", DIFF: "frontend/apps/web/src/café.tsx\0"})
    out = run_gate(shell)
    assert out["run"] is True


ZW = "\u200b"


def test_record_neutralises_mentions_and_references(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shell = make_shell({VIEW: "desc\n", EDIT: ""})
    text = table("| @octocat #12 Fixes #12 owner/repo#12 closes GH-12 | PASS |")
    record(write_table(tmp_path, text), shell)
    written = (tmp_path / ".context/pr-body.md").read_text()
    expected = f"@{ZW}octocat #{ZW}12 Fixes #{ZW}12 owner/repo#{ZW}12 closes GH-{ZW}12"
    assert f"| {expected} | PASS |" in written
    assert not re.search(r"@\w|#\d|GH-\d", written)


def test_record_neutralises_html_entities(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shell = make_shell({VIEW: "desc\n", EDIT: ""})
    record(write_table(tmp_path, table("| &commat;octocat &num;12 | PASS |")), shell)
    written = (tmp_path / ".context/pr-body.md").read_text()
    assert "| &amp;commat;octocat &amp;num;12 | PASS |" in written


def test_record_keeps_angle_bracket_entities_single_escaped(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shell = make_shell({VIEW: "desc\n", EDIT: ""})
    record(write_table(tmp_path, table("| x < 3 & y > 1 | PASS |")), shell)
    written = (tmp_path / ".context/pr-body.md").read_text()
    assert "| x &lt; 3 &amp; y &gt; 1 | PASS |" in written


def test_failed_rows_keep_original_text(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shell = make_shell({VIEW: "desc\n", EDIT: ""})
    out = record(write_table(tmp_path, table("| AC #3 @x gh-4 | FAIL |")), shell)
    written = (tmp_path / ".context/pr-body.md").read_text()
    assert out["failed_rows"] == ["| AC #3 @x gh-4 | FAIL |"]
    assert f"| AC #{ZW}3 @{ZW}x gh-{ZW}4 | FAIL |" in written


def test_record_preserves_body_outside_section(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    body = "Intro @alice\n\nCloses #34\n\n## Notes\nSee #5 and owner/repo#6\n"
    shell = make_shell({VIEW: body, EDIT: ""})
    record(write_table(tmp_path, table("| Fixes #12 | PASS |")), shell)
    written = (tmp_path / ".context/pr-body.md").read_text()
    assert written.startswith(body)
    assert written[len(body) :].startswith("\n## Web check\n")


TOKEN_TABLES = [
    table("| a | PASS |", "| b | FAIL |"),
    table("| a | PASS |", "| b | NOT RUN |"),
    table("| a | PASS |", "| b | UNSURE |"),
    table("| a | pass |"),
    table("| a | PASS |", header="| Step | Outcome |"),
    table("| a | NOT RUN |"),
    "all good, no table",
    "",
]


@pytest.mark.parametrize("text", TOKEN_TABLES)
def test_token_matches_record(tmp_path, monkeypatch, text):
    monkeypatch.chdir(tmp_path)
    f = write_table(tmp_path, text)
    recorded = record(f, make_shell({VIEW: "desc\n", EDIT: ""}))
    out = token(f)
    assert out == {k: recorded[k] for k in ("token", "failed_rows")}


def test_main_token_makes_no_shell_call(tmp_path, monkeypatch, capsys):
    def boom(*_a, **_k):
        raise AssertionError("shell call")

    monkeypatch.setattr(web_check, "_default_run_shell", boom)
    monkeypatch.setattr(subprocess, "run", boom)
    f = write_table(tmp_path, table("| a | PASS |"))
    assert web_check.main(["token", "--table-file", f]) == 0
    assert json.loads(capsys.readouterr().out) == {"token": "PASS", "failed_rows": []}


def test_main_token_missing_file_errors(tmp_path, capsys):
    assert web_check.main(["token", "--table-file", str(tmp_path / "nope.md")]) == 1
    assert "token" not in json.loads(capsys.readouterr().out)


def test_record_skip_line(tmp_path):
    shell = make_shell({})
    out = record(write_table(tmp_path, "SKIP: no UI source changed\n"), shell)
    assert out["token"] == "SKIP"
    assert out["reason"] == "no UI source changed"
    assert out["pr_body_updated"] is False
    assert shell.calls == []


@pytest.mark.parametrize(
    "line", ["`SKIP: no UI`", "**SKIP:** no UI", "skip: no UI", "`SKIP:` no UI"]
)
def test_record_skip_line_tolerates_markdown(tmp_path, line):
    out = record(write_table(tmp_path, line + "\n"), make_shell({}))
    assert out["token"] == "SKIP"
    assert out["reason"] == "no UI"


def test_record_skip_with_table_keeps_table_token(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shell = make_shell({VIEW: "desc\n", EDIT: ""})
    text = "SKIP: x\n" + table("| a | PASS |")
    assert record(write_table(tmp_path, text), shell)["token"] == "PASS"


def test_record_skip_must_be_whole_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shell = make_shell({VIEW: "desc\n", EDIT: ""})
    out = record(write_table(tmp_path, "intro\nSKIP: x\nmore\n"), shell)
    assert out["token"] != "SKIP"


def test_gate_rejects_dash_base_even_when_ticket_names_check(tmp_path, monkeypatch):
    skill(tmp_path, monkeypatch)
    ticket(tmp_path, "run /web-check")
    with pytest.raises(ValueError):
        gate(1, "o/r", "-x", run_shell=make_shell({LABELS: ""}))
