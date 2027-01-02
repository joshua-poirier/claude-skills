import base64
import http.client
import io
import json
import traceback
import urllib.error
import urllib.request
import urllib.response
from email.message import Message

import jira_api
import pytest
from jira_api import SETUP_STEPS, get_issue, normalize_key

_TOKEN = "fake-value-901"
_BASIC = base64.b64encode(f"dev@example.com:{_TOKEN}".encode()).decode()
_VARS = ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN")


def _http_error(code):
    return urllib.error.HTTPError(
        "https://x.invalid", code, "bad-value", Message(), None
    )


def _payload(fields):
    return json.dumps({"fields": fields}).encode()


class _FakeOpen:
    def __init__(self):
        self.requests = []
        self.result = _payload({"summary": "T", "description": "h2. A\n\n* one"})

    def __call__(self, request):
        self.requests.append(request)
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("JIRA_BASE_URL", "https://example.atlassian.net/")
    monkeypatch.setenv("JIRA_EMAIL", "dev@example.com")
    monkeypatch.setenv("JIRA_API_TOKEN", _TOKEN)


@pytest.fixture
def fake_open(monkeypatch):
    fake = _FakeOpen()
    monkeypatch.setattr(jira_api, "_open", fake)
    return fake


def _error(match=None):
    with pytest.raises(RuntimeError, match=match) as excinfo:
        get_issue("AB-1")
    # Chained causes can echo the URL or headers, so check the whole traceback.
    assert "bad-value" not in "".join(traceback.format_exception(excinfo.value))
    return str(excinfo.value)


@pytest.mark.parametrize(
    ("raw", "key"), [("AB-1", "AB-1"), ("PLAT2-40", "PLAT2-40"), ("ab-1", "AB-1")]
)
def test_normalize_key_accepts(raw, key):
    assert normalize_key(raw) == key


@pytest.mark.parametrize("raw", ["AB1", "12", "AB-1\n", "AB-1/../x"])
def test_normalize_key_rejects(raw):
    with pytest.raises(ValueError, match="PROJ-123"):
        normalize_key(raw)


def test_get_issue_returns_title_body_url(env, fake_open):
    assert get_issue("AB-1") == {
        "title": "T",
        "body": "h2. A\n\n* one",
        "url": "https://example.atlassian.net/browse/AB-1",
    }
    request = fake_open.requests[0]
    assert request.full_url == (
        "https://example.atlassian.net/rest/api/2/issue/AB-1?fields=summary,description"
    )
    assert request.unredirected_hdrs["Authorization"] == f"Basic {_BASIC}"
    assert "Authorization" not in request.headers


@pytest.mark.parametrize(
    "fields", [{"summary": "T", "description": None}, {"summary": "T"}]
)
def test_null_description_is_empty_body(env, fake_open, fields):
    fake_open.result = _payload(fields)
    assert get_issue("AB-1")["body"] == ""


def test_non_string_description_raises(env, fake_open):
    fake_open.result = _payload({"summary": "T", "description": {"type": "doc"}})
    _error("description")


def test_non_json_response_raises(env, fake_open):
    fake_open.result = b"<html>"
    _error("not JSON")


@pytest.mark.parametrize("raw", [b"[]", b"{}", b'{"fields": {}}'])
def test_unexpected_json_raises(env, fake_open, raw):
    fake_open.result = raw
    _error("summary")


@pytest.mark.parametrize("missing", [*[(name,) for name in _VARS], _VARS])
def test_missing_variables_are_all_named(env, fake_open, monkeypatch, missing):
    for name in missing:
        monkeypatch.delenv(name)
    message = _error()
    first_line = message.splitlines()[0]
    for name in _VARS:
        assert (name in first_line) == (name in missing)
    assert SETUP_STEPS in message


def test_values_are_stripped(env, fake_open, monkeypatch):
    monkeypatch.setenv("JIRA_API_TOKEN", f" {_TOKEN}\n")
    get_issue("AB-1")
    auth = fake_open.requests[0].unredirected_hdrs["Authorization"]
    assert auth == f"Basic {_BASIC}"


def test_whitespace_value_is_missing(env, fake_open, monkeypatch):
    monkeypatch.setenv("JIRA_EMAIL", "  ")
    _error("missing environment variable.*JIRA_EMAIL")


def test_base_url_must_be_https(env, fake_open, monkeypatch):
    monkeypatch.setenv("JIRA_BASE_URL", "http://example.atlassian.net")
    _error("https://")
    assert fake_open.requests == []


def test_invalid_key_makes_no_request(env, fake_open):
    with pytest.raises(ValueError):
        get_issue("AB-1/../x")
    assert fake_open.requests == []


@pytest.mark.parametrize("code", [401, 403])
def test_rejected_credentials(env, fake_open, code):
    fake_open.result = _http_error(code)
    message = _error("rejected")
    assert SETUP_STEPS in message
    assert _TOKEN not in message
    assert _BASIC not in message


def test_not_found(env, fake_open):
    fake_open.result = _http_error(404)
    message = _error("not found or not visible")
    for expected in ("AB-1", "JIRA_EMAIL", "JIRA_API_TOKEN", SETUP_STEPS):
        assert expected in message


def test_other_http_status(env, fake_open):
    fake_open.result = _http_error(500)
    _error("Jira returned HTTP 500")


def test_redirect_not_followed(env, monkeypatch):
    requested = []

    def redirect(handler, request):
        requested.append(request.full_url)
        headers = Message()
        headers["Location"] = "http://elsewhere.invalid/"
        response = urllib.response.addinfourl(
            io.BytesIO(), headers, request.full_url, 302
        )
        response.msg = "Found"
        return response

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", redirect)
    monkeypatch.setattr(urllib.request.HTTPHandler, "http_open", redirect)
    _error("redirect not followed")
    assert len(requested) == 1


def test_redirect_status(env, fake_open):
    fake_open.result = _http_error(302)
    message = _error("302")
    assert "JIRA_BASE_URL" in message
    assert "example.atlassian.net" not in message


@pytest.mark.parametrize(
    "exc",
    [
        ValueError("bad-value"),
        UnicodeEncodeError("ascii", "bad-value", 0, 1, "bad-value"),
    ],
)
def test_unbuildable_request(env, fake_open, exc):
    fake_open.result = exc
    _error("JIRA_BASE_URL")


@pytest.mark.parametrize(
    "exc",
    [
        urllib.error.URLError("bad-value"),
        TimeoutError(),
        http.client.InvalidURL("bad-value"),
    ],
)
def test_network_error(env, fake_open, exc):
    fake_open.result = exc
    _error("could not reach Jira")
