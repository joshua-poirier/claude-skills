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
