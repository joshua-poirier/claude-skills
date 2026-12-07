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
import shutil
import signal
import subprocess  # nosec B404
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal, cast

PLUGIN_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_SESSION_LIMIT = 25.0
DEFAULT_WEEKLY_LIMIT = 5.0


def _obj(value: object) -> dict[str, Any]:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def _events(log: str | os.PathLike[str]) -> Iterator[dict[str, Any]]:
    try:
        with open(log, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    yield _obj(event)
    except OSError:
        return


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


def _executable(path: str) -> bool:
    return os.path.isfile(path) and os.access(path, os.X_OK)


def resolve_binary(explicit: str | None = None) -> dict[str, str] | None:
    if explicit is not None:
        path = explicit if _executable(explicit) else None
    else:
        execpath = os.environ.get("CLAUDE_CODE_EXECPATH")
        path = execpath if execpath and _executable(execpath) else None
        path = path or shutil.which("claude")
    if path is None:
        return None
    try:
        proc = subprocess.run(  # nosec B603
            [path, "--version"], capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return {"path": path, "version": proc.stdout.strip()}


def child_env() -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k != "CLAUDE_CODE_SESSION_ID"
        and not k.startswith(("CLAUDE_CODE_MESSAGING_", "CONDUCTOR_SESSION_"))
    }
    env["CLAUDE_PLUGIN_ROOT"] = str(PLUGIN_ROOT)
    env["CLAUDE_SKILL_DIR"] = str(PLUGIN_ROOT / "skills" / "ticket-pickup")
    return env


def _killpg(pid: int, sig: int) -> None:
    try:
        os.killpg(pid, sig)
    except ProcessLookupError:
        pass


def launch(
    prompt_file: str | os.PathLike[str],
    cwd: str | os.PathLike[str],
    log_path: str | os.PathLike[str],
    timeout_s: float,
    model: str | None = None,
    session_id: str | None = None,
    *,
    binary: str | None = None,
    grace_s: float = 10.0,
) -> dict[str, Any]:
    if binary is None:
        found = resolve_binary()
        if found is None:
            raise FileNotFoundError("no claude binary found")
        binary = found["path"]
    session_id = session_id or str(uuid.uuid4())
    argv = [
        binary,
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--session-id",
        session_id,
    ]
    if model:
        argv += ["--model", model]
    timed_out = False
    with (
        open(prompt_file, "rb") as stdin,
        open(log_path, "wb") as stdout,
        open(f"{os.fspath(log_path)}.err", "wb") as stderr,
    ):
        proc = subprocess.Popen(  # nosec B603
            argv,
            cwd=cwd,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            env=child_env(),
            start_new_session=True,
        )
        try:
            try:
                proc.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                timed_out = True
                _killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(grace_s)
                except subprocess.TimeoutExpired:
                    _killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
                _killpg(proc.pid, signal.SIGKILL)
        except BaseException:
            _killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            raise
    return {
        "session_id": session_id,
        "exit_code": proc.returncode,
        "timed_out": timed_out,
        "log": os.fspath(log_path),
    }
