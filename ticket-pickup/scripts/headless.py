"""Launch, time out and parse headless `claude -p` runs without the defects of
backlog/scripts/bug_loop.py: it buffers the whole stream through
`capture_output`; on timeout it kills only `claude`, leaving `git`/`pytest`
grandchildren alive so `communicate()` can block on their pipe; it reads only
the `five_hour` window, so on claude 2.1.325-2.1.332, where the event carries
only `seven_day`, it finds no usage; it treats `is_error: false` as success
even when `permission_denials` is non-empty; and it does not record the
session id."""

import json
import os
from typing import Any, Literal, cast

DEFAULT_SESSION_LIMIT = 25.0
DEFAULT_WEEKLY_LIMIT = 5.0


def _obj(value: object) -> dict[str, Any]:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def _events(log: str | os.PathLike[str]) -> list[dict[str, Any]]:
    try:
        with open(log, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except OSError:
        return []
    events: list[dict[str, Any]] = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(_obj(event))
    return events


def _remaining(rate_event: dict[str, Any]) -> dict[str, float]:
    windows = _obj(_obj(rate_event.get("rate_limit_info")).get("unifiedWindows"))
    out: dict[str, float] = {}
    for name, window in windows.items():
        util = _obj(window).get("utilization")
        if isinstance(util, bool) or not isinstance(util, int | float):
            continue
        if 0 <= util <= 1:
            out[name] = round((1 - util) * 100, 2)
    return out


def parse_stream(log: str | os.PathLike[str]) -> dict[str, Any]:
    init_session: str | None = None
    result: dict[str, Any] | None = None
    rate: dict[str, Any] = {}
    for event in _events(log):
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            if init_session is None:
                init_session = event.get("session_id")
        elif kind == "result":
            result = event
        elif kind == "rate_limit_event":
            rate = event
    res = result or {}
    denials: Any = res.get("permission_denials", [])
    if not isinstance(denials, list):
        denials = [denials]
    rejected = _obj(rate.get("rate_limit_info")).get("status") == "rejected"
    return {
        "session_id": init_session or res.get("session_id"),
        "ok": result is not None and res.get("is_error") is False and not denials,
        "subtype": res.get("subtype"),
        "is_error": res.get("is_error"),
        "permission_denials": denials,
        "usage": res.get("usage"),
        "model_usage": res.get("modelUsage"),
        "total_cost_usd": res.get("total_cost_usd"),
        "remaining": _remaining(rate),
        "usage_exhausted": rejected or res.get("api_error_status") == 429,
    }


def usage_verdict(
    remaining: dict[str, float],
    session_limit: float = DEFAULT_SESSION_LIMIT,
    weekly_limit: float = DEFAULT_WEEKLY_LIMIT,
) -> Literal["ok", "low", "unknown"]:
    five, seven = remaining.get("five_hour"), remaining.get("seven_day")
    if five is None and seven is None:
        return "unknown"
    if (five is not None and five <= session_limit) or (
        seven is not None and seven <= weekly_limit
    ):
        return "low"
    return "ok"
