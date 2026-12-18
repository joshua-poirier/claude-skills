import json
import os
import re
import shutil
import signal
import subprocess  # nosec B404
import sys
import textwrap
import time
import uuid
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import headless
import pytest
from headless import (
    ACTIVITY_LIMIT,
    MANAGED_SETTINGS_PATHS,
    PERMISSION_MODE_ENV,
    PLUGIN_ROOT,
    REQUIRED_ALLOW_RULES,
    allowed_rules,
    covers,
    last_activity,
    launch,
    main,
    parse_stream,
    preflight,
    resolve_binary,
    rule_for,
    settings_paths,
    usage_verdict,
)


@pytest.fixture(autouse=True)
def _no_inherited_permission_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(PERMISSION_MODE_ENV, raising=False)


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


def test_parse_utilization_clamps_above_one_drops_invalid(tmp_path: Path) -> None:
    windows = {
        "five_hour": {"utilization": 1.5},
        "seven_day": {"utilization": "0.2"},
        "other": {"utilization": True},
        "neg": {"utilization": -0.1},
    }
    remaining = parse_stream(_write_log(tmp_path, [_rate(windows)]))["remaining"]
    assert remaining == {"five_hour": 0.0}
    assert usage_verdict(remaining) == "low"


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
import json, os, signal, subprocess, sys, time
if sys.argv[1:] == ["--version"]:
    print("9.9.9 (Claude Code)")
    sys.exit(int(os.environ.get("FAKE_CLAUDE_VERSION_EXIT", "0")))
if os.environ.get("FAKE_CLAUDE_TRAP_TERM"):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(300)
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
if pidfile and not os.environ.get("FAKE_CLAUDE_EXIT_NOW"):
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


def test_unattended_launch_disables_background_and_questions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    record = tmp_path / "rec.json"
    monkeypatch.setenv("FAKE_CLAUDE_RECORD", str(record))
    monkeypatch.delenv("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS", raising=False)
    _run(tmp_path, fake, timeout_s=30, unattended=True)
    rec = json.loads(record.read_text())
    assert rec["env"]["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"
    argv = rec["argv"]
    assert argv[argv.index("--disallowedTools") + 1] == "AskUserQuestion"
    _run(tmp_path, fake, timeout_s=30)
    rec = json.loads(record.read_text())
    assert "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS" not in rec["env"]
    assert "--disallowedTools" not in rec["argv"]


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


def test_launch_passes_permission_mode_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    record = tmp_path / "rec.json"
    monkeypatch.setenv("FAKE_CLAUDE_RECORD", str(record))
    monkeypatch.setenv(PERMISSION_MODE_ENV, "bypassPermissions")
    _run(tmp_path, fake, timeout_s=30)
    rec = json.loads(record.read_text())
    argv = rec["argv"]
    assert argv[argv.index("--permission-mode") + 1] == "bypassPermissions"
    assert rec["env"][PERMISSION_MODE_ENV] == "bypassPermissions"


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


def test_launch_escalates_to_sigkill_when_sigterm_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_CLAUDE_TRAP_TERM", "1")
    start = time.monotonic()
    result = _run(tmp_path, fake, timeout_s=2, grace_s=1)
    assert time.monotonic() - start < 8
    assert result["timed_out"] is True
    assert result["exit_code"] == -signal.SIGKILL


def test_launch_default_binary_from_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_claude(tmp_path, monkeypatch)
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("hi")
    result = launch(prompt, tmp_path, tmp_path / "out.jsonl", 30)
    assert result["exit_code"] == 0


def test_launch_logs_are_owner_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    result = _run(tmp_path, fake, timeout_s=30)
    for path in (result["log"], f"{result['log']}.err"):
        assert os.stat(path).st_mode & 0o777 == 0o600


def test_launch_tightens_existing_log_permissions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    log = tmp_path / "out.jsonl"
    log.write_text("old")
    log.chmod(0o644)
    _run(tmp_path, fake, timeout_s=30)
    assert log.stat().st_mode & 0o777 == 0o600


def test_launch_without_binary_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.delenv("CLAUDE_CODE_EXECPATH", raising=False)
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("hi")
    with pytest.raises(FileNotFoundError):
        launch(prompt, tmp_path, tmp_path / "out.jsonl", 30)


def test_launch_kills_child_when_on_start_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, grandchild: Path
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    pids: list[int] = []

    def on_start(pid: int) -> None:
        pids.append(pid)
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        _run(tmp_path, fake, timeout_s=30, on_start=on_start)
    assert len(pids) == 1
    with pytest.raises(ProcessLookupError):
        os.killpg(pids[0], 0)


def test_launch_uses_given_session_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    record = tmp_path / "rec.json"
    monkeypatch.setenv("FAKE_CLAUDE_RECORD", str(record))
    result = _run(tmp_path, fake, timeout_s=30, session_id="abc")
    argv = json.loads(record.read_text())["argv"]
    assert argv[argv.index("--session-id") + 1] == "abc"
    assert result["session_id"] == "abc"


def test_launch_refuses_symlinked_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    target = tmp_path / "target"
    target.write_text("keep")
    (tmp_path / "out.jsonl").symlink_to(target)
    with pytest.raises(OSError):
        _run(tmp_path, fake, timeout_s=30)
    assert target.read_text() == "keep"


def test_resolve_binary_version_failure_returns_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_CLAUDE_VERSION_EXIT", "1")
    assert resolve_binary(str(fake)) is None


def test_launch_normal_exit_reaps_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, grandchild: Path
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_CLAUDE_EXIT_NOW", "1")
    result = _run(tmp_path, fake, timeout_s=30)
    assert result["timed_out"] is False
    assert result["exit_code"] == 0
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


def test_rule_for() -> None:
    def bash(cmd: str | None) -> dict[str, Any]:
        return {"tool_name": "Bash", "tool_input": {"command": cmd} if cmd else {}}

    assert rule_for(bash("gh auth status")) == "Bash(gh:*)"
    assert rule_for(bash("FOO=1 git log")) == "Bash(git:*)"
    assert rule_for(bash(None)) == "Bash"
    assert rule_for({"tool_name": "Write"}) == "Edit"
    assert rule_for({"tool_name": "Skill"}) == "Skill"
    assert rule_for({}) == "<unknown tool>"


def test_covers() -> None:
    assert covers(["Bash"], "Bash(gh:*)")
    assert covers(["Bash(*)"], "Bash(gh:*)")
    assert covers(["Bash(gh *)"], "Bash(gh:*)")
    assert not covers(["Bash(git:*)"], "Bash(gh:*)")
    assert not covers(["Bash"], "Edit")


def test_allowed_rules_tolerates_bad_files(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{nope")
    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps({"permissions": {"allow": "Bash"}}))
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"permissions": {"allow": ["Edit"]}}))
    assert allowed_rules([bad, wrong, tmp_path / "missing.json", good]) == ["Edit"]


def test_settings_paths_include_managed(tmp_path: Path) -> None:
    paths = settings_paths(tmp_path)
    assert tuple(paths[-len(MANAGED_SETTINGS_PATHS) :]) == MANAGED_SETTINGS_PATHS


def _pf_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    allow: Sequence[str],
    *,
    write: bool = True,
    events: Sequence[dict[str, Any]] = (_INIT, _RESULT),
) -> tuple[Path, Path, Path]:
    monkeypatch.setattr(headless, "MANAGED_SETTINGS_PATHS", ())
    config = tmp_path / "config"
    config.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    cwd = tmp_path / "work"
    (cwd / ".claude").mkdir(parents=True)
    (cwd / ".claude" / "settings.local.json").write_text(
        json.dumps({"permissions": {"allow": list(allow)}})
    )
    run_dir = cwd / "run"
    emit = tmp_path / "emit.jsonl"
    emit.write_text("\n".join(json.dumps(e) for e in events) + "\n")
    monkeypatch.setenv("FAKE_CLAUDE_EMIT", str(emit))
    monkeypatch.delenv("FAKE_CLAUDE_WRITE", raising=False)
    if write:
        monkeypatch.setenv("FAKE_CLAUDE_WRITE", str(run_dir / "preflight.txt"))
    fake = fake_claude(tmp_path, monkeypatch)
    return cwd, run_dir, fake


def test_preflight_missing_gh_rule_halts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    allow = [r for r in REQUIRED_ALLOW_RULES if r != "Bash(gh:*)"]
    cwd, run_dir, fake = _pf_env(tmp_path, monkeypatch, allow)
    result = preflight(cwd, run_dir, binary=str(fake))
    assert result["ok"] is False
    assert result["missing_rules"] == ["Bash(gh:*)"]
    assert '"Bash(gh:*)"' in result["message"]
    assert ".claude/settings.local.json" in result["message"]


def test_preflight_bypass_mode_needs_no_allow_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cwd, run_dir, fake = _pf_env(tmp_path, monkeypatch, [])
    monkeypatch.setenv(PERMISSION_MODE_ENV, "bypassPermissions")
    result = preflight(cwd, run_dir, binary=str(fake))
    assert result["ok"] is True
    assert result["missing_rules"] == []


def test_preflight_broad_bash_rule_covers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cwd, run_dir, fake = _pf_env(
        tmp_path, monkeypatch, ["Bash", "Edit", "Skill", "Agent"]
    )
    result = preflight(cwd, run_dir, binary=str(fake))
    assert result["ok"] is True
    assert result["missing_rules"] == []
    assert result["binary"] == str(fake)
    assert result["message"] is None


def test_preflight_live_denial_halts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    denial = {"tool_name": "Bash", "tool_input": {"command": "gh auth status"}}
    cwd, run_dir, fake = _pf_env(
        tmp_path,
        monkeypatch,
        REQUIRED_ALLOW_RULES,
        events=[_INIT, {**_RESULT, "permission_denials": [denial]}],
    )
    result = preflight(cwd, run_dir, binary=str(fake))
    assert result["ok"] is False
    assert result["missing_rules"] == ["Bash(gh:*)"]


def test_preflight_denial_outside_required_rules_not_suggested(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    denial = {"tool_name": "Bash", "tool_input": {"command": "bash -c 'curl x'"}}
    cwd, run_dir, fake = _pf_env(
        tmp_path,
        monkeypatch,
        REQUIRED_ALLOW_RULES,
        events=[_INIT, {**_RESULT, "permission_denials": [denial]}],
    )
    result = preflight(cwd, run_dir, binary=str(fake))
    assert result["ok"] is False
    assert result["missing_rules"] == []
    assert "Add to" not in result["message"]
    assert any("outside the required rules" in e for e in result["errors"])


def test_preflight_refuses_symlinked_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cwd, run_dir, fake = _pf_env(tmp_path, monkeypatch, REQUIRED_ALLOW_RULES)
    run_dir.mkdir()
    target = tmp_path / "target"
    target.write_text("keep")
    (run_dir / "preflight-prompt.md").symlink_to(target)
    result = preflight(cwd, run_dir, binary=str(fake))
    assert result["ok"] is False
    assert any("preflight probe failed" in e for e in result["errors"])
    assert target.read_text() == "keep"


def test_cli_preflight_prints_one_json_line(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cwd, run_dir, fake = _pf_env(tmp_path, monkeypatch, REQUIRED_ALLOW_RULES)
    monkeypatch.chdir(cwd)
    code = main(["preflight", "--run-dir", str(run_dir), "--binary", str(fake)])
    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert len(lines) == 1
    assert json.loads(lines[0])["ok"] is True


def test_preflight_missing_file_halts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cwd, run_dir, fake = _pf_env(
        tmp_path, monkeypatch, REQUIRED_ALLOW_RULES, write=False
    )
    result = preflight(cwd, run_dir, binary=str(fake))
    assert result["ok"] is False
    assert any("preflight.txt" in e for e in result["errors"])


def test_preflight_no_binary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cwd, run_dir, _ = _pf_env(tmp_path, monkeypatch, REQUIRED_ALLOW_RULES)
    result = preflight(cwd, run_dir, binary=str(tmp_path / "nope"))
    assert result["ok"] is False
    assert result["binary"] is None
    assert result["remaining"] == {}
    assert any("no claude binary" in e for e in result["errors"])


def test_preflight_uses_haiku(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cwd, run_dir, fake = _pf_env(tmp_path, monkeypatch, REQUIRED_ALLOW_RULES)
    record = tmp_path / "rec.json"
    monkeypatch.setenv("FAKE_CLAUDE_RECORD", str(record))
    preflight(cwd, run_dir, binary=str(fake))
    argv = json.loads(record.read_text())["argv"]
    assert argv[argv.index("--model") + 1] == "haiku"


def test_preflight_returns_remaining(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rate = _rate({"five_hour": {"utilization": 0.28}})
    cwd, run_dir, fake = _pf_env(
        tmp_path, monkeypatch, REQUIRED_ALLOW_RULES, events=[_INIT, rate, _RESULT]
    )
    result = preflight(cwd, run_dir, binary=str(fake))
    assert result["remaining"] == {"five_hour": 72.0}
    assert result["usage_exhausted"] is False


def test_preflight_reports_usage_exhausted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rejected = _rate({}, status="rejected")
    cwd, run_dir, fake = _pf_env(
        tmp_path, monkeypatch, REQUIRED_ALLOW_RULES, events=[_INIT, rejected, _RESULT]
    )
    assert preflight(cwd, run_dir, binary=str(fake))["usage_exhausted"] is True


def test_preflight_unwritable_run_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cwd, _, fake = _pf_env(tmp_path, monkeypatch, REQUIRED_ALLOW_RULES)
    blocker = tmp_path / "file"
    blocker.write_text("x")
    result = preflight(cwd, blocker / "run", binary=str(fake))
    assert result["ok"] is False
    assert any("preflight probe failed" in e for e in result["errors"])


def _one_json_line(out: str) -> dict[str, Any]:
    lines = out.splitlines()
    assert len(lines) == 1
    return json.loads(lines[0])


def test_cli_bad_args_prints_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["preflight"]) == 2
    assert _one_json_line(capsys.readouterr().out)["status"] == "failed"


def test_cli_help_prints_one_json_line(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == 2
    assert _one_json_line(capsys.readouterr().out)["status"] == "failed"


def test_cli_parse_prints_one_json_line(tmp_path: Path) -> None:
    log = _write_log(tmp_path, [_INIT, _RESULT])
    proc = subprocess.run(  # nosec B603
        [sys.executable, str(PLUGIN_ROOT / "scripts" / "headless.py"), "parse"]
        + ["--log", str(log)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0
    assert "ok" in _one_json_line(proc.stdout)


def test_cli_never_crashes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["parse", "--log", str(tmp_path)]) in (0, 1)
    _one_json_line(capsys.readouterr().out)

    def boom(_log: object) -> dict[str, Any]:
        raise RuntimeError("boom")

    monkeypatch.setattr(headless, "parse_stream", boom)
    assert main(["parse", "--log", "x"]) == 1
    out = _one_json_line(capsys.readouterr().out)
    assert out["status"] == "failed"
    assert "RuntimeError" in out["error"]


AUTO_ALLOWED = {
    "cat", "ls", "head", "tail", "wc", "pwd", "sort", "uniq", "diff", "stat", "which",
}  # fmt: skip
_BUILTINS = {
    "[", "[[", "case", "esac", "in", "if", "then", "else", "elif", "fi", "for",
    "while", "do", "done", "echo", "printf", "cd", "set", "export", "test", "true",
    "false", "exit", "return", "read", "local",
}  # fmt: skip
_KEYWORDS = {"if", "then", "do", "else", "elif", "while", "until", "time"}
_HEREDOC = re.compile(r"<<-?\s*(?:'([^']+)'|\"([^\"]+)\"|([A-Za-z_][A-Za-z0-9_]*))")
_SPLIT = re.compile(r"\|\||&&|;;|;|(?<=\s)\||\$\(|`")


def _command_words(block: str) -> list[str]:
    logical: list[str] = []
    pending = ""
    for raw in block.splitlines():
        pending += raw[:-1] + " " if raw.endswith("\\") else raw
        if not raw.endswith("\\"):
            logical.append(pending)
            pending = ""
    words: list[str] = []
    terminator: str | None = None
    for line in logical:
        if terminator is not None:
            if line.strip() == terminator:
                terminator = None
            continue
        if line.lstrip().startswith("#"):
            continue
        heredoc = _HEREDOC.search(line)
        if heredoc:
            terminator = next(g for g in heredoc.groups() if g)
        for segment in _SPLIT.split(line):
            tokens = segment.strip().lstrip("({!").split()
            if tokens and tokens[0].endswith(")"):
                tokens = tokens[1:]
            while tokens and re.fullmatch(r"[A-Za-z_]\w*=.*", tokens[0]):
                tokens = tokens[1:]
            while tokens and tokens[0] in _KEYWORDS:
                tokens = tokens[1:]
            if (
                tokens
                and re.fullmatch(r"[A-Za-z0-9_.-]+", tokens[0])
                and tokens[0] not in _BUILTINS
            ):
                words.append(tokens[0])
    return words


def test_command_words_helper() -> None:
    block = (
        'X="$(date -u)" && git log | jq . || echo no\ncase "$a" in\n  *x*) Y=1 ;;\nesac'
    )
    assert _command_words(block) == ["date", "git", "jq"]
    block = 'if gh x; then git y; fi\nfor f in a; do jq . "$f"; done'
    assert _command_words(block) == ["gh", "git", "jq"]
    assert _command_words("git x --status ok|failure") == ["git"]


_FENCE = re.compile(r"^([ \t]*)```(?:bash|sh)\n(.*?)^\1```", re.S | re.M)


def _bash_blocks(text: str) -> list[str]:
    return [textwrap.dedent(m.group(2)) for m in _FENCE.finditer(text)]


def test_bash_blocks_helper_reads_indented_fences() -> None:
    text = "1. step\n\n   ```bash\n   cp a b\n   ```\n\n```sh\ngit x\n```\n"
    assert _bash_blocks(text) == ["cp a b\n", "git x\n"]


_ANY_FENCE = re.compile(r"^([ \t]*)```.*?^\1```", re.S | re.M)
_INLINE = re.compile(r"`([^`\n]+)`")
_NOT_COMMANDS = {"end", "record-note", "env"}


def _inline_commands(text: str) -> list[str]:
    return [
        word
        for span in _INLINE.findall(_ANY_FENCE.sub("", text))
        if " -" in span
        for word in _command_words(span)
        if word[0].islower() and word not in _NOT_COMMANDS
    ]


def test_inline_commands_helper() -> None:
    text = "Run `rm -f x`, then `gh x | xargs -0 git rm`; see `Plan -` and `end -s`.\n"
    text += "```\n`cp -r a b`\n```\n"
    assert _inline_commands(text) == ["rm", "gh", "xargs"]


def test_skill_bash_commands_covered() -> None:
    skill_dir = PLUGIN_ROOT / "skills" / "ticket-pickup"
    files = [skill_dir / "SKILL.md", *sorted((skill_dir / "phases").glob("*.md"))]
    words: set[str] = set()
    for f in files:
        text = f.read_text()
        for block in _bash_blocks(text):
            words.update(_command_words(block))
        words.update(_inline_commands(text))
    assert "python3" in words
    for word in sorted(words - AUTO_ALLOWED):
        assert covers(REQUIRED_ALLOW_RULES, f"Bash({word}:*)"), word


def _assistant(*blocks: dict[str, Any]) -> str:
    return json.dumps({"type": "assistant", "message": {"content": list(blocks)}})


def test_last_activity_reports_latest_tool_use(tmp_path: Path) -> None:
    log = tmp_path / "implement.log"
    bash = {"type": "tool_use", "name": "Bash", "input": {"command": "git status"}}
    log.write_text(
        _assistant({"type": "text", "text": "old"})
        + "\n"
        + _assistant(bash)
        + '\n{"type": "assist'
    )
    assert last_activity(log) == "Bash: git status"


def test_last_activity_missing_log_is_none(tmp_path: Path) -> None:
    assert last_activity(tmp_path / "absent.log") is None


def test_last_activity_redacts_before_truncating(tmp_path: Path) -> None:
    secret = "ghp_" + "a" * 36
    text = "x" * (ACTIVITY_LIMIT - 10) + " " + secret + " tail"
    log = tmp_path / "step.log"
    log.write_text(_assistant({"type": "text", "text": text}) + "\n")
    out = last_activity(log)
    assert out is not None
    assert "ghp_" not in out
    assert len(out) <= ACTIVITY_LIMIT


def test_last_activity_takes_last_block_in_file_order(tmp_path: Path) -> None:
    log = tmp_path / "step.log"
    read = {"type": "tool_use", "name": "Read", "input": {"file_path": "a.py"}}
    log.write_text(_assistant(read, {"type": "text", "text": "done\n  reading"}))
    assert last_activity(log) == "done reading"


def test_last_activity_skips_blank_text(tmp_path: Path) -> None:
    log = tmp_path / "step.log"
    log.write_text(
        _assistant({"type": "text", "text": "real"}, {"type": "text", "text": " \n"})
    )
    assert last_activity(log) == "real"


def test_last_activity_tool_use_without_string_input(tmp_path: Path) -> None:
    log = tmp_path / "step.log"
    todo = {"type": "tool_use", "name": "TodoWrite", "input": {"todos": [1]}}
    log.write_text(_assistant(todo) + "\n")
    assert last_activity(log) == "TodoWrite"


def test_parse_stream_flags_expired_token(tmp_path: Path) -> None:
    expired = {**_RESULT, "is_error": True, "api_error_status": 401}
    assert parse_stream(_write_log(tmp_path, [_INIT, expired]))["auth_expired"] is True
    assert parse_stream(_write_log(tmp_path, [_INIT, _RESULT]))["auth_expired"] is False


def test_launch_resume_uses_resume_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    record = tmp_path / "rec.json"
    monkeypatch.setenv("FAKE_CLAUDE_RECORD", str(record))
    _run(tmp_path, fake, timeout_s=30, session_id="abc", resume=True)
    argv = json.loads(record.read_text())["argv"]
    assert argv[argv.index("--resume") + 1] == "abc"
    assert "--session-id" not in argv


def test_launch_resume_requires_session_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_claude(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        _run(tmp_path, fake, timeout_s=30, resume=True)
