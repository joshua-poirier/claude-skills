"""Launch, time out and parse headless `claude -p` runs."""

import argparse
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess  # nosec B404
import uuid
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any, BinaryIO, Literal, cast

import redact_secrets

PLUGIN_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_SESSION_LIMIT = 25.0
DEFAULT_WEEKLY_LIMIT = 5.0
ACTIVITY_LIMIT = 160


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
        if util >= 0:
            out[name] = max(0.0, round((1 - util) * 100, 2))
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
        "auth_expired": res.get("api_error_status") == 401,
    }


def _render(block: dict[str, Any]) -> str | None:
    if block.get("type") == "text" and isinstance(block.get("text"), str):
        return block["text"] if block["text"].strip() else None
    if block.get("type") != "tool_use":
        return None
    name = str(block.get("name") or "tool")
    arg = next(
        (v for v in _obj(block.get("input")).values() if isinstance(v, str)), None
    )
    return name if arg is None else f"{name}: {arg}"


def last_activity(log: str | os.PathLike[str]) -> str | None:
    """Latest assistant tool call or message in a stream-json log, redacted."""
    latest = None
    for event in _events(log):
        if event.get("type") != "assistant":
            continue
        content = _obj(event.get("message")).get("content")
        blocks = cast("list[object]", content) if isinstance(content, list) else []
        for block in blocks:
            latest = _render(_obj(block)) or latest
    if latest is None:
        return None
    # Redact before cutting, so a secret straddling the cut cannot leak a prefix.
    return redact_secrets.redact(" ".join(latest.split()))[:ACTIVITY_LIMIT]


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


def child_env(unattended: bool = False) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k != "CLAUDE_CODE_SESSION_ID"
        and not k.startswith(("CLAUDE_CODE_MESSAGING_", "CONDUCTOR_SESSION_"))
    }
    env["CLAUDE_PLUGIN_ROOT"] = str(PLUGIN_ROOT)
    env["CLAUDE_SKILL_DIR"] = str(PLUGIN_ROOT / "skills" / "ticket-pickup")
    if unattended:
        env["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] = "1"
    return env


def _private_log(path: str | os.PathLike[str]) -> BinaryIO:
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
    fd = os.open(path, flags, 0o600)
    os.fchmod(fd, 0o600)
    return os.fdopen(fd, "wb")


def _killpg(pid: int, sig: int) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pid, sig)


# Headless children never inherit the parent session's permission mode, so a
# bypass parent's children fall back to allow rules and halt on every denial.
PERMISSION_MODE_ENV = "PICKUP_PERMISSION_MODE"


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
    on_start: Callable[[int], None] | None = None,
    unattended: bool = False,
    resume: bool = False,
) -> dict[str, Any]:
    if resume and not session_id:
        raise ValueError("resume requires a session_id")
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
        "--resume" if resume else "--session-id",
        session_id,
    ]
    if model:
        argv += ["--model", model]
    if mode := os.environ.get(PERMISSION_MODE_ENV):
        argv += ["--permission-mode", mode]
    if unattended:
        argv += ["--disallowedTools", "AskUserQuestion"]
    timed_out = False
    with (
        open(prompt_file, "rb") as stdin,
        _private_log(log_path) as stdout,
        _private_log(f"{os.fspath(log_path)}.err") as stderr,
    ):
        proc = subprocess.Popen(  # nosec B603
            argv,
            cwd=cwd,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            env=child_env(unattended),
            start_new_session=True,
        )
        try:
            if on_start:
                on_start(proc.pid)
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


REQUIRED_ALLOW_RULES: tuple[str, ...] = (
    "Bash(python3:*)",
    "Bash(git:*)",
    "Bash(gh:*)",
    "Bash(jq:*)",
    "Bash(mkdir:*)",
    "Bash(grep:*)",
    "Bash(uv:*)",
    "Bash(date:*)",
    "Bash(cp:*)",
    "Bash(rm:*)",
    "Bash(xargs:*)",
    "Edit",
    "Skill",
    "Agent",
)

MANAGED_SETTINGS_PATHS = (
    Path("/Library/Application Support/ClaudeCode/managed-settings.json"),
    Path("/etc/claude-code/managed-settings.json"),
)

_BASH_RULE = re.compile(r"Bash\((.+):\*\)")
_EDIT_TOOLS = {"Write", "MultiEdit", "NotebookEdit"}

_PROBE_PROMPT = (
    "Use the Bash tool to run each of these commands, one call each: "
    "git rev-parse HEAD, gh auth status, python3 --version. Then use the Write "
    "tool to write their combined output to {out}. Do nothing else."
)


def covers(rules: Iterable[str], needed: str) -> bool:
    granted = set(rules)
    if needed in granted:
        return True
    m = _BASH_RULE.fullmatch(needed)
    return bool(m) and bool(granted & {"Bash", "Bash(*)", f"Bash({m.group(1)} *)"})


def rule_for(denial: dict[str, Any]) -> str:
    tool = denial.get("tool_name")
    if not isinstance(tool, str) or not tool:
        return "<unknown tool>"
    if tool in _EDIT_TOOLS:
        return "Edit"
    if tool != "Bash":
        return tool
    command = _obj(denial.get("tool_input")).get("command")
    for token in command.split() if isinstance(command, str) else []:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", token):
            return f"Bash({token}:*)"
    return "Bash"


def settings_paths(cwd: Path) -> list[Path]:
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    return [
        config / "settings.json",
        cwd / ".claude" / "settings.json",
        cwd / ".claude" / "settings.local.json",
        *MANAGED_SETTINGS_PATHS,
    ]


def allowed_rules(paths: list[Path]) -> list[str]:
    rules: list[str] = []
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        allow = _obj(_obj(data).get("permissions")).get("allow")
        if isinstance(allow, list):
            rules += [r for r in cast("list[object]", allow) if isinstance(r, str)]
    return rules


def _probe(
    cwd: Path, run_dir: Path, path: str, timeout_s: float
) -> tuple[dict[str, Any] | None, list[str]]:
    errors: list[str] = []
    out = run_dir.resolve() / "preflight.txt"
    try:
        run_dir.mkdir(parents=True, exist_ok=True)
        out.unlink(missing_ok=True)
        prompt = run_dir / "preflight-prompt.md"
        with _private_log(prompt) as fh:
            fh.write(_PROBE_PROMPT.format(out=out).encode())
        launched = launch(
            prompt, cwd, run_dir / "preflight.log", timeout_s, "haiku", binary=path
        )
    except OSError as exc:
        return None, [f"preflight probe failed: {type(exc).__name__}: {exc}"]
    parsed = parse_stream(launched["log"])
    if launched["timed_out"]:
        errors.append(f"preflight child timed out after {timeout_s:g}s")
    if parsed["is_error"] is not False:
        errors.append(f"preflight child failed (subtype={parsed['subtype']})")
    if not out.exists():
        errors.append("preflight.txt was not written")
    return parsed, errors


def preflight(
    cwd: Path,
    run_dir: Path,
    *,
    binary: str | None = None,
    timeout_s: float = 300,
) -> dict[str, Any]:
    allowed = allowed_rules(settings_paths(cwd))
    missing = [r for r in REQUIRED_ALLOW_RULES if not covers(allowed, r)]
    if os.environ.get(PERMISSION_MODE_ENV) == "bypassPermissions":
        missing = []
    errors: list[str] = []
    remaining: dict[str, float] = {}
    exhausted = False
    found = resolve_binary(binary)
    if found is None:
        errors.append(
            "no claude binary found (checked --binary, $CLAUDE_CODE_EXECPATH, PATH)"
        )
    else:
        parsed, probe_errors = _probe(cwd, run_dir, found["path"], timeout_s)
        errors += probe_errors
        if parsed is not None:
            remaining = parsed["remaining"]
            exhausted = parsed["usage_exhausted"]
            inside = run_dir.resolve().is_relative_to(cwd.resolve())
            for denial in parsed["permission_denials"]:
                d = _obj(denial)
                rule = rule_for(d)
                error = f"preflight child was denied {d.get('tool_name')}"
                if rule not in REQUIRED_ALLOW_RULES:
                    error += f" (needs {rule}, outside the required rules)"
                elif rule not in missing:
                    missing.append(rule)
                if d.get("tool_name") == "Write" and not inside:
                    error += (
                        " (run_dir is outside the working directory; headless"
                        " claude denies writes there regardless of Edit rules)"
                    )
                errors.append(error)
    ok = not errors and not missing
    message: str | None = None
    if not ok:
        lines = list(errors)
        if missing:
            allow = json.dumps(missing)
            lines.append(
                f'Add to "permissions": {{"allow": {allow}}} '
                "in .claude/settings.local.json"
            )
        message = "\n".join(lines)
    return {
        "ok": ok,
        "binary": found["path"] if found else None,
        "version": found["version"] if found else None,
        "missing_rules": missing,
        "remaining": remaining,
        "usage_exhausted": exhausted,
        "errors": errors,
        "message": message,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="headless", add_help=False)
    sub = parser.add_subparsers(dest="command", required=True)
    p_pre = sub.add_parser("preflight", add_help=False)
    p_pre.add_argument("--run-dir", required=True)
    p_pre.add_argument("--binary")
    p_parse = sub.add_parser("parse", add_help=False)
    p_parse.add_argument("--log", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
    except SystemExit:
        print(json.dumps({"status": "failed", "error": "invalid arguments"}))
        return 2
    try:
        if args.command == "preflight":
            result = preflight(Path.cwd(), Path(args.run_dir), binary=args.binary)
            code = 0 if result["ok"] else 1
        else:
            result = parse_stream(args.log)
            code = 0
    except Exception as exc:  # noqa: BLE001 — never-crash backstop
        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
