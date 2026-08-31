import json

import pytest
from ticket_read import fetch_issue, format_ticket_md


def test_format_ticket_md_single_ticket_no_epic():
    ticket = {
        "title": "T4: deterministic mechanical steps",
        "body": "Ticket body text.",
    }
    result = format_ticket_md(431, ticket)
    assert result == (
        "# Ticket: #431 — T4: deterministic mechanical steps\n\nTicket body text.\n"
    )


def test_format_ticket_md_with_epic():
    ticket = {
        "title": "T4: deterministic mechanical steps",
        "body": "Ticket body text.",
    }
    epic = {
        "title": "Epic: make /ticket-pickup token-efficient",
        "body": "Epic body text.",
    }
    result = format_ticket_md(431, ticket, epic_number=427, epic=epic)
    assert result == (
        "# Epic: #427 — Epic: make /ticket-pickup token-efficient\n"
        "\n"
        "Epic body text.\n"
        "\n"
        "---\n"
        "\n"
        "# Ticket: #431 — T4: deterministic mechanical steps\n"
        "\n"
        "Ticket body text.\n"
    )


def test_format_ticket_md_preserves_body_verbatim():
    """Bodies containing markdown structure (headers, checklists, code
    fences) must survive untouched — this is a verbatim transcription, not a
    reformat."""
    ticket = {
        "title": "T4",
        "body": (
            "## Acceptance criteria\n\n- [ ] one\n- [ ] two\n\n"
            "```bash\ngh issue view\n```"
        ),
    }
    result = format_ticket_md(431, ticket)
    assert "## Acceptance criteria\n\n- [ ] one\n- [ ] two" in result
    assert "```bash\ngh issue view\n```" in result


def test_format_ticket_md_strips_trailing_newline_in_body():
    """Real `gh issue view --json body` output routinely ends bodies in a
    trailing newline. format_ticket_md's own separators already supply the
    blank line, so a body-trailing \\n must not add a second one — otherwise
    every real ticket gets stray blank lines the fixture-based tests (which
    use bodies without a trailing \\n) never catch."""
    ticket = {"title": "T4", "body": "Ticket body text.\n"}
    epic = {"title": "Epic", "body": "Epic body text.\n"}
    result = format_ticket_md(431, ticket, epic_number=427, epic=epic)
    assert result == (
        "# Epic: #427 — Epic\n"
        "\n"
        "Epic body text.\n"
        "\n"
        "---\n"
        "\n"
        "# Ticket: #431 — T4\n"
        "\n"
        "Ticket body text.\n"
    )


class FakeShell:
    def __init__(self, outputs):
        self.outputs = dict(outputs)
        self.calls = []

    def __call__(self, cmd):
        self.calls.append(cmd)
        key = tuple(cmd)
        if key not in self.outputs:
            raise AssertionError(f"unscripted command: {cmd}")
        result = self.outputs[key]
        if isinstance(result, Exception):
            raise result
        return result


def test_fetch_issue_parses_gh_json_output():
    cmd = ("gh", "issue", "view", "431", "--repo", "org/repo", "--json", "title,body")
    shell = FakeShell({cmd: json.dumps({"title": "T4", "body": "body text"})})
    result = fetch_issue(431, "org/repo", shell)
    assert result == {"title": "T4", "body": "body text"}
    assert shell.calls == [list(cmd)]


def test_fetch_issue_raises_on_shell_failure():
    cmd = ("gh", "issue", "view", "431", "--repo", "org/repo", "--json", "title,body")
    shell = FakeShell({cmd: RuntimeError("gh: issue not found")})
    with pytest.raises(RuntimeError, match="issue not found"):
        fetch_issue(431, "org/repo", shell)


def test_main_writes_ticket_md_without_epic(tmp_path, monkeypatch):
    import ticket_read as mod

    calls = []

    def fake_run_shell(cmd):
        calls.append(cmd)
        return json.dumps({"title": "T4", "body": "body text"})

    monkeypatch.setattr(mod, "_default_run_shell", fake_run_shell)
    out_path = tmp_path / "ticket.md"

    rc = mod.main(["--ticket", "431", "--repo", "org/repo", "--out", str(out_path)])

    assert rc == 0
    assert out_path.read_text() == "# Ticket: #431 — T4\n\nbody text\n"
    assert len(calls) == 1


def test_main_writes_ticket_md_with_epic(tmp_path, monkeypatch):
    import ticket_read as mod

    responses = {
        (
            "gh",
            "issue",
            "view",
            "431",
            "--repo",
            "org/repo",
            "--json",
            "title,body",
        ): json.dumps({"title": "T4", "body": "ticket body"}),
        (
            "gh",
            "issue",
            "view",
            "427",
            "--repo",
            "org/repo",
            "--json",
            "title,body",
        ): json.dumps({"title": "Epic", "body": "epic body"}),
    }

    def fake_run_shell(cmd):
        return responses[tuple(cmd)]

    monkeypatch.setattr(mod, "_default_run_shell", fake_run_shell)
    out_path = tmp_path / "ticket.md"

    rc = mod.main(
        [
            "--ticket",
            "431",
            "--epic",
            "427",
            "--repo",
            "org/repo",
            "--out",
            str(out_path),
        ]
    )

    assert rc == 0
    content = out_path.read_text()
    assert content.startswith(
        "# Epic: #427 — Epic\n\nepic body\n\n---\n\n# Ticket: #431 — T4"
    )


def test_main_reports_failure_on_shell_error(tmp_path, monkeypatch, capsys):
    import ticket_read as mod

    def fake_run_shell(cmd):
        raise RuntimeError("gh: issue not found")

    monkeypatch.setattr(mod, "_default_run_shell", fake_run_shell)
    out_path = tmp_path / "ticket.md"

    rc = mod.main(["--ticket", "431", "--repo", "org/repo", "--out", str(out_path)])

    assert rc == 1
    outcome = json.loads(capsys.readouterr().out)
    assert outcome["status"] == "failed"
    assert "issue not found" in outcome["error"]
    assert not out_path.exists()
