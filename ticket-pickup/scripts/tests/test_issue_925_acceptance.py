import ast
import json
import sys
import traceback
from pathlib import Path

import jira_api
import pytest

_TOKEN = "fake-value-925"
_VARS = ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN")


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JIRA_BASE_URL", "https://example.atlassian.net")
    monkeypatch.setenv("JIRA_EMAIL", "dev@example.com")
    monkeypatch.setenv("JIRA_API_TOKEN", _TOKEN)


def _reply(monkeypatch: pytest.MonkeyPatch, result: bytes | Exception) -> None:
    def fake(_: object) -> bytes:
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(jira_api, "_open", fake)


def test_ac2_imports_are_standard_library() -> None:
    tree = ast.parse(Path(jira_api.__file__).read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module or ".")
    assert {name.split(".")[0] for name in names} <= sys.stdlib_module_names


def test_ac3_get_issue_returns_title_body_url(
    env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    fields = {"summary": "Title", "description": "Body"}
    _reply(monkeypatch, json.dumps({"fields": fields}).encode())
    assert jira_api.get_issue("AB-1") == {
        "title": "Title",
        "body": "Body",
        "url": "https://example.atlassian.net/browse/AB-1",
    }


@pytest.mark.parametrize(
    ("raw", "key"), [("proj-7", "PROJ-7"), ("Data_2-40", "DATA_2-40")]
)
def test_ac4_any_project_key_is_upper_cased(raw: str, key: str) -> None:
    assert jira_api.normalize_key(raw) == key


@pytest.mark.parametrize("raw", ["", "AB1", "12", "AB-", "-1", "AB-1\n", "AB-1/x"])
def test_ac5_malformed_key_raises_value_error(raw: str) -> None:
    with pytest.raises(ValueError, match="invalid Jira key"):
        jira_api.normalize_key(raw)


def test_ac6_unset_variables_are_all_named(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _VARS:
        monkeypatch.delenv(name, raising=False)
    _reply(monkeypatch, AssertionError("no request expected"))
    with pytest.raises(RuntimeError) as excinfo:
        jira_api.get_issue("AB-1")
    message = str(excinfo.value)
    first_line = message.splitlines()[0]
    assert all(name in first_line for name in _VARS)
    assert jira_api.SETUP_STEPS in message


@pytest.mark.parametrize(
    "result",
    [TimeoutError("bad-value"), ValueError("bad-value"), b"bad-value", b"{}"],
)
def test_ac8_failures_raise_runtime_error_without_values(
    env: None, monkeypatch: pytest.MonkeyPatch, result: bytes | Exception
) -> None:
    _reply(monkeypatch, result)
    with pytest.raises(RuntimeError) as excinfo:
        jira_api.get_issue("AB-1")
    shown = "".join(traceback.format_exception(excinfo.value))
    assert "bad-value" not in shown
    assert _TOKEN not in shown
