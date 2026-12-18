"""Acceptance tests for issue #829: the runner resumes a child that stopped early."""

from __future__ import annotations

import json
import pathlib
import sys
from types import SimpleNamespace
from typing import Any

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))

import pickup_runner  # noqa: E402

BRANCH = "829-x"
RUN_ID = "20261218T000001Z-ticket-829-1"
OK = {"type": "result", "is_error": False}
EXPIRED = {"type": "result", "is_error": True, "api_error_status": 401}


def _make_run(root: pathlib.Path, done_phases: int) -> pathlib.Path:
    run_dir = root / ".context" / "runs" / RUN_ID
    run_dir.mkdir(parents=True)
    record = {
        "schema_version": 1,
        "ticket": 829,
        "github_repo": "o/r",
        "pr_base": "origin/main",
        "flags": [],
        "phase_state": {f"phase{n}": "success" for n in range(1, done_phases + 1)},
        "artifact_hashes": {},
    }
    (run_dir / "run.json").write_text(json.dumps(record))
    return run_dir


_ROOT = pathlib.Path()


def _impl_written() -> bool:
    return any(_ROOT.glob("**/implement.json"))


def _shell(argv: list[str], **_k: Any) -> Any:
    out = BRANCH + "\n" if argv[:3] == ["git", "branch", "--show-current"] else ""
    if argv[:3] == ["gh", "pr", "view"] and _impl_written():
        out = json.dumps({"url": "http://pr/1", "headRefName": BRANCH, "state": "OPEN"})
    return SimpleNamespace(returncode=0, stdout=out, stderr="")


def _plan() -> dict[str, Any]:
    return {"stop": "done"}


def _impl() -> dict[str, Any]:
    return {"branch": BRANCH, "pr_url": "http://pr/1"}


class Child:
    """Scripted launch: each attempt is (event, output-or-None, timed_out)."""

    def __init__(self, name: str, attempts: list[tuple[dict, Any, bool]]) -> None:
        self.name, self.attempts, self.calls = name, attempts, []

    def __call__(
        self, prompt: pathlib.Path, _cwd: Any, log: pathlib.Path, *_a: Any, **kw: Any
    ) -> dict[str, Any]:
        if log.name != self.name.replace(".json", ".log"):
            raise RuntimeError("past the step under test")
        n = len(self.calls)
        self.calls.append({"prompt": prompt, "log": log, **kw})
        event, output, timed_out = self.attempts[n]
        log.write_text(json.dumps(event) + "\n")
        if output is not None:
            (log.parent / self.name).write_text(json.dumps(output))
        return {"session_id": "s1", "timed_out": timed_out}


def _go(root: pathlib.Path, done: int, child: Child) -> dict[str, Any]:
    global _ROOT
    _ROOT = root
    _make_run(root, done)
    result, _ = pickup_runner.run(RUN_ID, cwd=root, launch=child, run_shell=_shell)
    return result


def test_plan_resumed_after_early_end(tmp_path: pathlib.Path) -> None:
    child = Child("plan.json", [(OK, None, False), (OK, _plan(), False)])
    result = _go(tmp_path, 1, child)
    assert result.get("halt_reason") != "invalid-output:plan"
    assert (tmp_path / ".context" / "runs" / RUN_ID / "runner" / "plan.json").exists()
    assert len(child.calls) == 2
    assert child.calls[1]["resume"] is True
    assert child.calls[1]["session_id"] == "s1"
    run_dir = tmp_path / ".context" / "runs" / RUN_ID
    resume_prompt = run_dir / "runner" / "plan-resume-prompt.md"
    assert str(run_dir / "runner" / "plan.json") in resume_prompt.read_text()
    assert (run_dir / "runner" / "plan.1.log").exists()


def test_implement_resumed_after_early_end(tmp_path: pathlib.Path) -> None:
    child = Child("implement.json", [(OK, None, False), (OK, _impl(), False)])
    result = _go(tmp_path, 2, child)
    assert len(child.calls) == 2
    assert result["halt_reason"] == "launch-failed:adversarial_review"


def test_resume_failure_halts_invalid_output(tmp_path: pathlib.Path) -> None:
    child = Child("implement.json", [(OK, None, False), (OK, None, False)])
    result = _go(tmp_path, 2, child)
    assert result["halt_reason"] == "invalid-output:implement"
    assert "resume" in result["hint"]
    assert len(child.calls) == 2


def test_invalid_output_deleted_before_resume(tmp_path: pathlib.Path) -> None:
    seen: list[bool] = []

    class Spy(Child):
        def __call__(self, prompt, cwd, log, *a, **kw):  # type: ignore[no-untyped-def]
            if self.calls and log.name == "implement.log":
                seen.append((log.parent / "implement.json").exists())
            return super().__call__(prompt, cwd, log, *a, **kw)

    child = Spy("implement.json", [(OK, {"branch": 1}, False), (OK, _impl(), False)])
    _go(tmp_path, 2, child)
    assert seen == [False]


def test_auth_expired_resumed_on_other_step(tmp_path: pathlib.Path) -> None:
    run_dir = _make_run(tmp_path, 0)
    child = Child("other.json", [(EXPIRED, None, False), (OK, None, False)])
    ctx = pickup_runner.Ctx(
        run_dir, tmp_path, {}, {"other": 1}, child, _shell, None, None, None
    )
    valid = lambda: len(child.calls) > 1  # noqa: E731
    pickup_runner.run_child(ctx, "other", "phase1", None, "p", None, valid, None)
    assert len(child.calls) == 2
    assert child.calls[1]["resume"] is True


def test_resume_prompt_says_json_only_for_json_output(tmp_path: pathlib.Path) -> None:
    run_dir = _make_run(tmp_path, 0)
    child = Child("other.json", [(EXPIRED, None, False), (OK, None, False)])
    ctx = pickup_runner.Ctx(
        run_dir, tmp_path, {}, {"other": 1}, child, _shell, None, None, None
    )
    table = run_dir / "web-check-table.md"
    valid = lambda: len(child.calls) > 1  # noqa: E731
    pickup_runner.run_child(ctx, "other", "phase1", None, "p", table, valid, None)
    text = (run_dir / "runner" / "other-resume-prompt.md").read_text()
    assert f"write it to {table}." in text
    assert "as JSON" not in text


def test_auth_expired_with_valid_output_is_not_resumed(tmp_path: pathlib.Path) -> None:
    run_dir = _make_run(tmp_path, 0)
    child = Child("other.json", [(EXPIRED, None, False)])
    ctx = pickup_runner.Ctx(
        run_dir, tmp_path, {}, {"other": 1}, child, _shell, None, None, None
    )
    pickup_runner.run_child(ctx, "other", "phase1", None, "p", None, lambda: True, None)
    assert len(child.calls) == 1


def test_auth_expired_is_best_effort() -> None:
    assert pickup_runner._best_effort(pickup_runner.Halt("child-auth-expired:siblings"))


def test_double_401_halts_without_third_launch(tmp_path: pathlib.Path) -> None:
    child = Child("implement.json", [(EXPIRED, None, False), (EXPIRED, None, False)])
    result = _go(tmp_path, 2, child)
    assert result["halt_reason"] == "child-auth-expired:implement"
    assert len(child.calls) == 2


def test_stale_401_does_not_mislabel_invalid_output(tmp_path: pathlib.Path) -> None:
    child = Child("implement.json", [(EXPIRED, None, False), (OK, None, False)])
    result = _go(tmp_path, 2, child)
    assert result["halt_reason"] == "invalid-output:implement"


def test_timeout_is_not_retried(tmp_path: pathlib.Path) -> None:
    child = Child("implement.json", [(OK, None, True)])
    result = _go(tmp_path, 2, child)
    assert result["halt_reason"] == "timeout:implement"
    assert len(child.calls) == 1


def test_timeout_on_second_attempt_halts(tmp_path: pathlib.Path) -> None:
    child = Child("implement.json", [(OK, None, False), (OK, None, True)])
    result = _go(tmp_path, 2, child)
    assert result["halt_reason"] == "timeout:implement"
    assert len(child.calls) == 2


def test_denial_is_not_retried(tmp_path: pathlib.Path) -> None:
    denied = {**OK, "permission_denials": [{"tool_name": "Bash", "tool_input": {}}]}
    child = Child("plan.json", [(denied, None, False)])
    result = _go(tmp_path, 1, child)
    assert result["halt_reason"] == "permission-denied:plan"
    assert len(child.calls) == 1


def test_implement_resumed_past_denial(tmp_path: pathlib.Path) -> None:
    denied = {**OK, "permission_denials": [{"tool_name": "Bash", "tool_input": {}}]}
    child = Child("implement.json", [(denied, None, False), (OK, _impl(), False)])
    result = _go(tmp_path, 2, child)
    assert len(child.calls) == 2
    assert result["halt_reason"] == "launch-failed:adversarial_review"


def test_denial_before_clean_resume_is_noted(tmp_path: pathlib.Path) -> None:
    curl = {"tool_name": "Bash", "tool_input": {"command": "curl x"}}
    denied = {**OK, "permission_denials": [curl]}
    child = Child("implement.json", [(denied, None, False), (OK, _impl(), False)])
    _go(tmp_path, 2, child)
    run_dir = tmp_path / ".context" / "runs" / RUN_ID
    record = json.loads((run_dir / "run.json").read_text())
    note = next(w for w in record["notes"]["warning"] if "curl" in w)
    assert "continued past denied commands" in note
    assert "resume" in note
    assert child.calls[1]["resume"] is True
    assert (run_dir / "runner" / "implement.json").exists()


def test_denial_before_failed_resume_halts_with_denial(tmp_path: pathlib.Path) -> None:
    curl = {"tool_name": "Bash", "tool_input": {"command": "curl x"}}
    denied = {**OK, "permission_denials": [curl]}
    child = Child("implement.json", [(denied, None, False), (OK, None, False)])
    result = _go(tmp_path, 2, child)
    assert result["halt_reason"] == "permission-denied:implement"
    assert "curl" in result["hint"]
