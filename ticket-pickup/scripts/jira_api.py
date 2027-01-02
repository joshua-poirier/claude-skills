"""Read one Jira Cloud issue over REST."""

import base64
import http.client
import json
import os
import re
import urllib.error
import urllib.request
from typing import Any

_TIMEOUT_SECONDS = 60
_KEY = re.compile(r"[A-Z][A-Z0-9_]*-[0-9]+")

SETUP_STEPS = """To set up Jira access:
1. Create an API token (without scopes) at https://id.atlassian.com/manage-profile/security/api-tokens
2. export JIRA_BASE_URL=https://<your-site>.atlassian.net
3. export JIRA_EMAIL=<your Atlassian account email>
4. export JIRA_API_TOKEN=<the token>"""


def normalize_key(raw: str) -> str:
    key = raw.upper()
    if not _KEY.fullmatch(key):
        raise ValueError(f"invalid Jira key '{raw}': expected a key like PROJ-123")
    return key


def _config() -> tuple[str, str, str]:
    names = ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN")
    values = [os.environ.get(name, "").strip() for name in names]
    missing = [name for name, value in zip(names, values, strict=True) if not value]
    if missing:
        raise RuntimeError(
            f"missing environment variable(s): {', '.join(missing)}\n{SETUP_STEPS}"
        )
    base, email, token = values
    base = base.rstrip("/")
    if not base.startswith("https://"):
        raise RuntimeError("JIRA_BASE_URL must start with https://")
    return base, email, token


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # A followed redirect could go to http:// and would drop the auth header.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(request: urllib.request.Request) -> bytes:
    opener = urllib.request.build_opener(_NoRedirect)
    with opener.open(request, timeout=_TIMEOUT_SECONDS) as response:
        return response.read()


def _status_message(code: int, key: str) -> str:
    if code in (401, 403):
        return f"Jira rejected the credentials (HTTP {code})\n{SETUP_STEPS}"
    if code == 404:
        return (
            f"Jira issue {key} not found or not visible to this account. "
            "If the key is correct, check JIRA_EMAIL and JIRA_API_TOKEN\n"
            f"{SETUP_STEPS}"
        )
    if 300 <= code < 400:
        return f"Jira returned HTTP {code} (redirect not followed); check JIRA_BASE_URL"
    return f"Jira returned HTTP {code}"


def _request(key: str) -> tuple[str, Any]:
    base, email, token = _config()
    # `from None` throughout: the underlying errors can echo the URL or headers.
    try:
        request = urllib.request.Request(
            f"{base}/rest/api/2/issue/{key}?fields=summary,description"
        )
        auth = base64.b64encode(f"{email}:{token}".encode()).decode()
        request.add_unredirected_header("Authorization", f"Basic {auth}")
        raw = _open(request)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(_status_message(exc.code, key)) from None
    except ValueError:
        raise RuntimeError(
            "could not build a request from JIRA_BASE_URL; check its value"
        ) from None
    except (OSError, http.client.HTTPException) as exc:
        raise RuntimeError(f"could not reach Jira ({type(exc).__name__})") from None
    try:
        return base, json.loads(raw)
    except ValueError:
        raise RuntimeError("Jira response was not JSON") from None


def get_issue(key: str) -> dict[str, str]:
    key = normalize_key(key)
    base, data = _request(key)
    fields = data.get("fields") if isinstance(data, dict) else None
    if not isinstance(fields, dict) or not isinstance(fields.get("summary"), str):
        raise RuntimeError("Jira response has no summary")
    description = fields.get("description")
    if description is not None and not isinstance(description, str):
        raise RuntimeError("Jira returned a description that is not text")
    return {
        "title": fields["summary"],
        "body": description or "",
        "url": f"{base}/browse/{key}",
    }
