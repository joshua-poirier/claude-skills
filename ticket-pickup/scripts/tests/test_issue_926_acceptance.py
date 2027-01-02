import json
from pathlib import Path

import jira_api
import pytest
import ticket_read

_VARS = ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN")


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    seen: list[object] = []
    fields = {"summary": "Title", "description": "h2. A\n\n* one"}

    def fake(request: object) -> bytes:
        seen.append(request)
        return json.dumps({"fields": fields}).encode()

    monkeypatch.setattr(jira_api, "_open", fake)
    monkeypatch.setenv("JIRA_BASE_URL", "https://example.atlassian.net")
    monkeypatch.setenv("JIRA_EMAIL", "dev@example.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "fake-value-926")
    return seen


def _run(out: Path, *args: str) -> int:
    return ticket_read.main(["--source", "jira", *args, "--out", str(out)])


def test_ac1_writes_ticket_verbatim(
    calls: list[object], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "ticket.md"
    assert _run(out, "--ticket", "PROJ-123") == 0
    expected = "# Ticket: PROJ-123 — Title\n\nh2. A\n\n* one\n"
    assert out.read_text(encoding="utf-8") == expected
    assert json.loads(capsys.readouterr().out) == {
        "status": "success",
        "path": str(out),
    }


@pytest.mark.parametrize("missing", [*((name,) for name in _VARS), _VARS])
def test_ac2_missing_variables_are_named_with_setup_steps(
    calls: list[object],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    missing: tuple[str, ...],
) -> None:
    for name in missing:
        monkeypatch.delenv(name)
    assert _run(tmp_path / "ticket.md", "--ticket", "AB-1") != 0
    error = json.loads(capsys.readouterr().out)["error"]
    first_line = error.splitlines()[0]
    assert all(name in first_line for name in missing)
    assert "Create an API token" in error
    assert all(f"export {name}=" in error for name in _VARS)
    assert calls == []


@pytest.mark.parametrize(
    ("raw", "key"), [("AB-1", "AB-1"), ("PLAT2-40", "PLAT2-40"), ("ab-1", "AB-1")]
)
def test_ac4_any_project_key_is_accepted(
    calls: list[object], tmp_path: Path, raw: str, key: str
) -> None:
    out = tmp_path / "ticket.md"
    assert _run(out, "--ticket", raw) == 0
    assert out.read_text(encoding="utf-8").startswith(f"# Ticket: {key} — ")


@pytest.mark.parametrize("raw", ["AB1", "12"])
def test_ac4_malformed_key_is_rejected(
    calls: list[object],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    raw: str,
) -> None:
    out = tmp_path / "ticket.md"
    assert _run(out, "--ticket", raw) != 0
    assert "expected a key like" in json.loads(capsys.readouterr().out)["error"]
    assert calls == []
    assert not out.exists()
