import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from headless import (
    PLUGIN_ROOT,
    launch,
    parse_stream,
    resolve_binary,
    usage_verdict,
)

_RESULT: dict[str, Any] = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "session_id": "s-1",
    "permission_denials": [],
    "usage": {"input_tokens": 1},
    "modelUsage": {"m": {"costUSD": 0.1}},
    "total_cost_usd": 0.1,
}
_INIT: dict[str, Any] = {"type": "system", "subtype": "init", "session_id": "s-1"}


def _write_log(tmp_path: Path, events: Sequence[dict[str, Any] | str]) -> Path:
    log = tmp_path / "stream.jsonl"
    log.write_text(
        "\n".join(e if isinstance(e, str) else json.dumps(e) for e in events) + "\n"
    )
    return log


def _rate(windows: dict[str, Any], status: str = "allowed") -> dict[str, Any]:
    return {
        "type": "rate_limit_event",
        "rate_limit_info": {"status": status, "unifiedWindows": windows},
    }


def test_parse_normal_result(tmp_path: Path) -> None:
    parsed = parse_stream(_write_log(tmp_path, [_INIT, _RESULT]))
    assert parsed["ok"] is True
    assert parsed["session_id"] == "s-1"
    assert parsed["subtype"] == "success"
    assert parsed["total_cost_usd"] == 0.1
    assert parsed["usage"] == _RESULT["usage"]
    assert parsed["model_usage"] == _RESULT["modelUsage"]
    assert parsed["usage_exhausted"] is False


def test_parse_permission_denials_not_ok(tmp_path: Path) -> None:
    denial = {"tool_name": "Bash", "tool_input": {"command": "gh auth status"}}
    result = {**_RESULT, "permission_denials": [denial]}
    parsed = parse_stream(_write_log(tmp_path, [_INIT, result]))
    assert parsed["ok"] is False
    assert len(parsed["permission_denials"]) == 1


def test_parse_no_result_not_ok(tmp_path: Path) -> None:
    parsed = parse_stream(_write_log(tmp_path, [_INIT]))
    assert parsed["ok"] is False
    assert parsed["subtype"] is None


def test_parse_missing_log(tmp_path: Path) -> None:
    parsed = parse_stream(tmp_path / "nope.jsonl")
    assert parsed["ok"] is False
    assert parsed["remaining"] == {}
    assert parsed["session_id"] is None


def test_parse_seven_day_only(tmp_path: Path) -> None:
    events = [_INIT, _rate({"seven_day": {"utilization": 0.75}}), _RESULT]
    assert parse_stream(_write_log(tmp_path, events))["remaining"] == {
        "seven_day": 25.0
    }


def test_parse_two_windows(tmp_path: Path) -> None:
    windows = {"five_hour": {"utilization": 0.28}, "seven_day": {"utilization": 0.5}}
    parsed = parse_stream(_write_log(tmp_path, [_rate(windows)]))
    assert parsed["remaining"] == {"five_hour": 72.0, "seven_day": 50.0}


def test_parse_uses_last_rate_limit_event(tmp_path: Path) -> None:
    events = [
        _rate({"five_hour": {"utilization": 0.1}, "seven_day": {"utilization": 0.1}}),
        _rate({"five_hour": {"utilization": 0.6}}),
    ]
    assert parse_stream(_write_log(tmp_path, events))["remaining"] == {
        "five_hour": 40.0
    }


def test_parse_invalid_utilization_dropped(tmp_path: Path) -> None:
    windows = {
        "five_hour": {"utilization": 1.5},
        "seven_day": {"utilization": "0.2"},
        "other": {"utilization": True},
    }
    assert parse_stream(_write_log(tmp_path, [_rate(windows)]))["remaining"] == {}


def test_parse_skips_garbage_lines(tmp_path: Path) -> None:
    events: Sequence[dict[str, Any] | str] = [
        "not json",
        "[1,2]",
        _INIT,
        _RESULT,
        '{"type": "res',
    ]
    assert parse_stream(_write_log(tmp_path, events))["ok"] is True


def test_parse_rejected_rate_limit_exhausted(tmp_path: Path) -> None:
    events = [_rate({}, status="rejected")]
    assert parse_stream(_write_log(tmp_path, events))["usage_exhausted"] is True


def test_parse_429_result_exhausted(tmp_path: Path) -> None:
    result = {**_RESULT, "is_error": True, "api_error_status": 429}
    parsed = parse_stream(_write_log(tmp_path, [_INIT, result]))
    assert parsed["usage_exhausted"] is True
    assert parsed["ok"] is False


@pytest.mark.parametrize(
    ("remaining", "expected"),
    [
        ({"five_hour": 24}, "low"),
        ({"five_hour": 25}, "low"),
        ({"five_hour": 26}, "ok"),
        ({"seven_day": 4}, "low"),
        ({"seven_day": 5}, "low"),
        ({"seven_day": 6}, "ok"),
        ({"five_hour": 80, "seven_day": 5}, "low"),
        ({"five_hour": 80, "seven_day": 50}, "ok"),
        ({}, "unknown"),
        ({"other": 10}, "unknown"),
    ],
)
def test_usage_verdict_table(remaining: dict[str, float], expected: str) -> None:
    assert usage_verdict(remaining) == expected


def test_usage_verdict_custom_limits() -> None:
    assert usage_verdict({"five_hour": 40}, session_limit=50) == "low"


def test_parse_last_result_wins(tmp_path: Path) -> None:
    bad = {**_RESULT, "is_error": True}
    parsed = parse_stream(_write_log(tmp_path, [_INIT, _RESULT, bad]))
    assert parsed["ok"] is False
    assert parsed["is_error"] is True


def test_parse_session_id_falls_back_to_result(tmp_path: Path) -> None:
    assert parse_stream(_write_log(tmp_path, [_RESULT]))["session_id"] == "s-1"


_FAKE = """#!{py}
import json, os, subprocess, sys, time
if sys.argv[1:] == ["--version"]:
    print("9.9.9 (Claude Code)")
    sys.exit(0)
pidfile = os.environ.get("FAKE_CLAUDE_GRANDCHILD_PIDFILE")
if pidfile:
    gc = subprocess.Popen(["sleep", "300"])
    with open(pidfile, "w") as fh:
        fh.write(str(gc.pid))
record = os.environ.get("FAKE_CLAUDE_RECORD")
if record:
    with open(record, "w") as fh:
        json.dump(
            {{"argv": sys.argv, "env": dict(os.environ), "stdin": sys.stdin.read()}},
            fh,
        )
if pidfile:
    time.sleep(300)
emit = os.environ.get("FAKE_CLAUDE_EMIT")
if emit:
    with open(emit) as fh:
        for line in fh:
            print(line.rstrip("\\n"), flush=True)
write = os.environ.get("FAKE_CLAUDE_WRITE")
if write:
    with open(write, "w") as fh:
        fh.write("ok\\n")
sys.exit(int(os.environ.get("FAKE_CLAUDE_EXIT", "0")))
"""


def fake_claude(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str = "bin"
) -> Path:
    bindir = tmp_path / name
    bindir.mkdir()
    path = bindir / "claude"
    path.write_text(_FAKE.format(py=sys.executable))
    path.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("CLAUDE_CODE_EXECPATH", raising=False)
    return path


@pytest.fixture
def grandchild(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    pidfile = tmp_path / "gc.pid"
    monkeypatch.setenv("FAKE_CLAUDE_GRANDCHILD_PIDFILE", str(pidfile))
    yield pidfile
    if pidfile.exists():
        try:
            os.kill(int(pidfile.read_text()), 9)
        except (ProcessLookupError, ValueError):
            pass


def _gone(pid: int, within: float = 5.0) -> bool:
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


def _run(
    tmp_path: Path, fake: Path, prompt: str = "hello", **kw: Any
) -> dict[str, Any]:
    prompt_file = tmp_path / "prompt.txt"
    prompt_file.write_text(prompt)
    return launch(prompt_file, tmp_path, tmp_path / "out.jsonl", binary=str(fake), **kw)


def test_resolve_binary_explicit_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_claude(tmp_path, monkeypatch, "path")
    env_fake = fake_claude(tmp_path, monkeypatch, "env")
    explicit = fake_claude(tmp_path, monkeypatch, "explicit")
    monkeypatch.setenv("CLAUDE_CODE_EXECPATH", str(env_fake))
    found = resolve_binary(str(explicit))
    assert found == {"path": str(explicit), "version": "9.9.9 (Claude Code)"}


def test_resolve_binary_explicit_missing_returns_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_claude(tmp_path, monkeypatch)
    assert resolve_binary(str(tmp_path / "nope")) is None


def test_resolve_binary_execpath_before_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_fake = fake_claude(tmp_path, monkeypatch, "env")
    path_fake = fake_claude(tmp_path, monkeypatch, "path")
    monkeypatch.setenv("CLAUDE_CODE_EXECPATH", str(env_fake))
    assert shutil.which("claude") == str(path_fake)
    found = resolve_binary()
    assert found is not None
    assert found["path"] == str(env_fake)


def test_resolve_binary_path_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    found = resolve_binary()
    assert found is not None
    assert found["path"] == str(fake)


def test_resolve_binary_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.delenv("CLAUDE_CODE_EXECPATH", raising=False)
    assert resolve_binary() is None


def test_launch_normal_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    emit = _write_log(tmp_path, [_INIT, _RESULT])
    record = tmp_path / "rec.json"
    monkeypatch.setenv("FAKE_CLAUDE_EMIT", str(emit))
    monkeypatch.setenv("FAKE_CLAUDE_RECORD", str(record))
    result = _run(tmp_path, fake, timeout_s=30)
    assert result["timed_out"] is False
    assert result["exit_code"] == 0
    assert parse_stream(result["log"])["ok"] is True
    assert str(uuid.UUID(result["session_id"])) == result["session_id"]
    argv = json.loads(record.read_text())["argv"]
    assert argv[argv.index("--session-id") + 1] == result["session_id"]


def test_launch_argv_is_clean(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    record = tmp_path / "rec.json"
    monkeypatch.setenv("FAKE_CLAUDE_RECORD", str(record))
    text = "SECRET-PROMPT-TEXT --dangerously-skip-permissions"
    _run(tmp_path, fake, text, timeout_s=30)
    rec = json.loads(record.read_text())
    argv: list[str] = rec["argv"]
    for bad in (
        "--dangerously-skip-permissions",
        "bypassPermissions",
        "--allowedTools",
        "--allowed-tools",
        "--no-session-persistence",
    ):
        assert bad not in argv
    assert not any("SECRET-PROMPT-TEXT" in a for a in argv)
    assert rec["stdin"] == text
    assert {"-p", "stream-json", "--verbose"} <= set(argv)
    assert "--model" not in argv
    _run(tmp_path, fake, text, timeout_s=30, model="haiku")
    argv = json.loads(record.read_text())["argv"]
    assert argv[argv.index("--model") + 1] == "haiku"


def test_launch_scrubs_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    record = tmp_path / "rec.json"
    monkeypatch.setenv("FAKE_CLAUDE_RECORD", str(record))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "x")
    monkeypatch.setenv("CLAUDE_CODE_MESSAGING_SOCKET", "x")
    monkeypatch.setenv("CONDUCTOR_SESSION_ID", "x")
    monkeypatch.setenv("KEEP_ME", "1")
    _run(tmp_path, fake, timeout_s=30)
    env = json.loads(record.read_text())["env"]
    for gone in (
        "CLAUDE_CODE_SESSION_ID",
        "CLAUDE_CODE_MESSAGING_SOCKET",
        "CONDUCTOR_SESSION_ID",
    ):
        assert gone not in env
    assert env["KEEP_ME"] == "1"
    assert env["CLAUDE_PLUGIN_ROOT"] == str(PLUGIN_ROOT)
    assert env["CLAUDE_SKILL_DIR"].endswith("skills/ticket-pickup")


def test_launch_timeout_kills_grandchild(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, grandchild: Path
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    start = time.monotonic()
    result = _run(tmp_path, fake, timeout_s=3, grace_s=1)
    assert time.monotonic() - start < 9
    assert result["timed_out"] is True
    assert grandchild.exists(), "fake claude never wrote the grandchild pidfile"
    assert _gone(int(grandchild.read_text()))


def test_launch_interrupt_kills_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, grandchild: Path
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    real_wait = subprocess.Popen[bytes].wait
    calls: list[int] = []

    def wait(self: subprocess.Popen[bytes], timeout: float | None = None) -> int:
        calls.append(1)
        if len(calls) == 1:
            deadline = time.monotonic() + 5
            while (
                not (grandchild.exists() and grandchild.read_text())
                and time.monotonic() < deadline
            ):
                time.sleep(0.05)
            raise KeyboardInterrupt
        return real_wait(self, timeout)

    monkeypatch.setattr(subprocess.Popen, "wait", wait)
    with pytest.raises(KeyboardInterrupt):
        _run(tmp_path, fake, timeout_s=30)
    assert _gone(int(grandchild.read_text()))
