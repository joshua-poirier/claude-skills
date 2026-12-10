"""Acceptance tests for issue #758: continue past permission denials."""

from __future__ import annotations

import json
import pathlib
import sys
from typing import Any

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "ticket-pickup" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import pickup_runner  # noqa: E402
from run_state import _write_run  # noqa: E402  # pyright: ignore


def _ctx(tmp_path: pathlib.Path, denials: list[Any]) -> pickup_runner.Ctx:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    _write_run(str(run_dir), {"attempt": 1})

    def launch(
        prompt: pathlib.Path, cwd: pathlib.Path, log: pathlib.Path, *_a: Any, **_k: Any
    ) -> dict[str, Any]:
        result = {"type": "result", "is_error": False, "permission_denials": denials}
        log.write_text(json.dumps(result) + "\n")
        return {"session_id": "s1", "timed_out": False}

    def run_shell(argv: list[str], **_k: Any) -> Any:
        raise AssertionError("no shell expected")

    return pickup_runner.Ctx(
        run_dir=run_dir,
        cwd=tmp_path,
        inputs={},
        caps={"implement": 1, "plan": 1},
        launch=launch,
        run_shell=run_shell,
        session_limit=None,
        weekly_limit=None,
        binary=None,
    )


def _run(ctx: pickup_runner.Ctx, step: str, valid: bool) -> None:
    pickup_runner.run_child(ctx, step, step, None, "p", None, lambda: valid, state=None)


def _warnings(ctx: pickup_runner.Ctx) -> list[str]:
    record = json.loads((ctx.run_dir / "run.json").read_text())
    return record.get("notes", {}).get("warning", [])


DENIAL = [{"tool_name": "Bash", "tool_input": {"command": "rm -rf secretdir"}}]


def test_denial_with_valid_output_continues_and_lists_commands(
    tmp_path: pathlib.Path,
) -> None:
    """A child with a denial and valid output does not halt the run, and the
    terminal summary lists the denied commands."""
    ctx = _ctx(tmp_path, DENIAL)
    _run(ctx, "implement", valid=True)
    assert any("rm -rf secretdir" in w for w in _warnings(ctx))


def test_denial_with_invalid_output_halts_permission_denied(
    tmp_path: pathlib.Path,
) -> None:
    """A child with a denial and missing or invalid output halts with
    `permission-denied:<step>`."""
    ctx = _ctx(tmp_path, DENIAL)
    with pytest.raises(pickup_runner.Halt) as exc:
        _run(ctx, "implement", valid=False)
    assert exc.value.reason == "permission-denied:implement"
    assert "rm -rf secretdir" in (exc.value.hint or "")


def test_step_without_continue_decision_halts_on_denial(
    tmp_path: pathlib.Path,
) -> None:
    """Each step has a stated decision on whether its validator is strong
    enough to continue past a denial."""
    assert "implement" in pickup_runner.CONTINUE_PAST_DENIAL
    assert "adversarial_review" not in pickup_runner.CONTINUE_PAST_DENIAL
    ctx = _ctx(tmp_path, DENIAL)
    with pytest.raises(pickup_runner.Halt) as exc:
        _run(ctx, "plan", valid=True)
    assert exc.value.reason == "permission-denied:plan"


def test_denied_commands_are_redacted(tmp_path: pathlib.Path) -> None:
    """Recorded commands go through `redact_secrets`."""
    secret = "ghp_" + "a" * 36
    denial = [{"tool_name": "Bash", "tool_input": {"command": f"curl {secret}"}}]
    ctx = _ctx(tmp_path, denial)
    _run(ctx, "implement", valid=True)
    warnings = _warnings(ctx)
    assert warnings
    assert all(secret not in w for w in warnings)
