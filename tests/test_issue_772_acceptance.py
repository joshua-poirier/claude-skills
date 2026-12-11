"""Acceptance test for issue #772."""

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


def test_plan_step_passes_explicit_model(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan step passes an explicit `--model`; the user's default model does not change the plan model."""  # noqa: E501
    settings = tmp_path / "home" / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({"model": "haiku"}))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    _write_run(str(run_dir), {"attempt": 1, "phase_state": {}})
    models: list[str | None] = []

    def launch(
        _prompt: pathlib.Path,
        _cwd: pathlib.Path,
        log: pathlib.Path,
        _timeout: float,
        model: str | None = None,
        **_k: Any,
    ) -> dict[str, Any]:
        models.append(model)
        log.write_text(json.dumps({"type": "result", "is_error": False}) + "\n")
        (run_dir / "runner" / "plan.json").write_text(json.dumps({"stop": "done"}))
        return {"session_id": "s1", "timed_out": False}

    def run_shell(argv: list[str], **_k: Any) -> Any:
        raise AssertionError("no shell expected")

    ctx = pickup_runner.Ctx(
        run_dir=run_dir,
        cwd=tmp_path,
        inputs={
            "ticket": 1,
            "github_repo": "o/r",
            "pr_base": "main",
            "epic": None,
            "record": {"flags": []},
        },
        caps={"plan": 1},
        launch=launch,
        run_shell=run_shell,
        session_limit=None,
        weekly_limit=None,
        binary=None,
    )

    with pytest.raises(pickup_runner.Halt, match="phase2-stopped"):
        pickup_runner._phase2(ctx)  # pyright: ignore[reportPrivateUsage]

    assert len(models) == 1
    assert models[0] and models[0] != "haiku"
