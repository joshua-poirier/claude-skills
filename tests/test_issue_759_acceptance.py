"""Acceptance tests for issue #759: runner halts say what is wrong and how to resume."""

from __future__ import annotations

import json
import pathlib
import shlex
import sys
from types import SimpleNamespace
from typing import Any

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "ticket-pickup" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import pickup_runner  # noqa: E402

BASE = "origin/main"
BRANCH = "759-x"
URL = "https://github.com/o/r/pull/9"
PR = {"url": URL, "headRefName": BRANCH, "state": "OPEN"}
GOOD = {"branch": BRANCH, "pr_url": URL}


def _make_run(root: pathlib.Path, phase_state: dict[str, str]) -> pathlib.Path:
    run_dir = root / ".context" / "runs" / "r1"
    run_dir.mkdir(parents=True)
    record = {
        "schema_version": 1,
        "ticket": 759,
        "github_repo": "o/r",
        "pr_base": BASE,
        "flags": [],
        "phase_state": phase_state,
        "artifact_hashes": {},
    }
    (run_dir / "run.json").write_text(json.dumps(record))
    return run_dir


def _shell(
    branch: str = BRANCH, pr: dict[str, Any] | None = PR, ancestor: bool = True
) -> Any:
    def run_shell(argv: list[str], **_k: Any) -> Any:
        out, rc = "", 0
        if argv[:3] == ["git", "branch", "--show-current"]:
            out = branch + "\n"
        elif argv[:3] == ["git", "merge-base", "--is-ancestor"]:
            rc = 0 if ancestor else 1
        elif argv[:3] == ["gh", "pr", "view"]:
            out, rc = (json.dumps(pr), 0) if pr else ("", 1)
        return SimpleNamespace(returncode=rc, stdout=out, stderr="")

    return run_shell


def _no_launch(*_a: Any, **_k: Any) -> dict[str, Any]:
    raise AssertionError("no child expected")


def _interrupted(
    tmp_path: pathlib.Path, implement: dict[str, Any] | None, **shell: Any
) -> tuple[dict[str, Any], pathlib.Path]:
    state = {"phase1": "success", "phase2": "success", "phase3": "started"}
    run_dir = _make_run(tmp_path, state)
    (run_dir / "runner").mkdir()
    if implement is not None:
        (run_dir / "runner" / "implement.json").write_text(json.dumps(implement))
    result, code = pickup_runner.run(
        "r1", cwd=tmp_path, launch=_no_launch, run_shell=_shell(**shell)
    )
    assert code == 1
    assert result["halt_reason"] == "phase3-interrupted"
    return result, run_dir


def _cases() -> dict[str, dict[str, Any]]:
    cases: dict[str, dict[str, Any]] = {
        "no-fields": {"implement": {}},
        "wrong-branch": {"implement": {**GOOD, "branch": "other-branch"}},
        "no-pr": {"implement": GOOD, "pr": None},
        "wrong-url": {"implement": {**GOOD, "pr_url": URL + "0"}},
        "stale-base": {"implement": GOOD, "ancestor": False},
    }
    return cases


def test_each_failing_condition_has_its_own_hint(tmp_path: pathlib.Path) -> None:
    """Each `_implement_ok` condition that fails produces its own hint."""
    hints: dict[str, str] = {}
    for name, case in _cases().items():
        root = tmp_path / name
        root.mkdir()
        result, _ = _interrupted(root, **case)
        hints[name] = result["hint"]
    assert all(hints.values())
    assert len(set(hints.values())) == len(hints)


def test_stale_base_hint_says_merge_base_and_push(tmp_path: pathlib.Path) -> None:
    """The stale-base case says to merge `<pr_base>` and push."""
    result, _ = _interrupted(tmp_path, GOOD, ancestor=False)
    assert f"git merge {BASE}" in result["hint"]
    assert "git push" in result["hint"]


def test_status_returns_hint_for_halted_run(tmp_path: pathlib.Path) -> None:
    """`status` returns the hint for a halted run."""
    _interrupted(tmp_path, GOOD, ancestor=False)
    got = pickup_runner.status("r1", context_dir=str(tmp_path / ".context"))
    assert got["state"] == "halted"
    assert got["hint"]
    assert f"git merge {BASE}" in got["hint"]


def test_permission_denied_halt_names_redacted_commands(
    tmp_path: pathlib.Path,
) -> None:
    """A `permission-denied` halt names the denied commands (redacted)."""
    secret = "ghp_" + "a" * 36
    command = f"rm -rf secretdir {secret}"
    denial = [{"tool_name": "Bash", "tool_input": {"command": command}}]

    def launch(
        prompt: pathlib.Path, cwd: pathlib.Path, log: pathlib.Path, *_a: Any, **_k: Any
    ) -> dict[str, Any]:
        result = {"type": "result", "is_error": False, "permission_denials": denial}
        log.write_text(json.dumps(result) + "\n")
        return {"session_id": "s1", "timed_out": False}

    _make_run(tmp_path, {"phase1": "success", "phase2": "success"})
    result, _ = pickup_runner.run(
        "r1", cwd=tmp_path, launch=launch, run_shell=_shell(pr=None)
    )
    assert result["halt_reason"] == "permission-denied:implement"
    assert "rm -rf secretdir" in result["hint"]
    assert secret not in result["hint"]


def test_resume_command_works_as_written(tmp_path: pathlib.Path) -> None:
    """A hint that gives a resume command gives one that works as written."""
    root = tmp_path / "dir with space"
    root.mkdir()
    result, _ = _interrupted(root, GOOD, ancestor=False)
    command = result["hint"].split("Resume: ", 1)[1]
    words = shlex.split(command)
    assert words[0] == "cd"
    assert pathlib.Path(words[1]).resolve() == root.resolve()
    assert words[2] == "&&"
    assert words[3] == "python3"
    assert pathlib.Path(words[4]).is_file()
    assert words[5] == "start"
    args = dict(zip(words[6::2], words[7::2], strict=True))
    assert args["--run-id"] == "r1"
    assert (pathlib.Path(args["--context-dir"]) / "runs" / "r1" / "run.json").is_file()
