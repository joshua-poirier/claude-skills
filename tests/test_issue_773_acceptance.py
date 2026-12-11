"""Acceptance tests for issue #773: a child's stop reason reaches the operator."""

from __future__ import annotations

import json
import pathlib
import sys
from types import SimpleNamespace
from typing import Any

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ticket-pickup" / "scripts"))
sys.path.insert(0, str(ROOT / "epic-pickup" / "scripts"))

import epic_runner  # noqa: E402
import pickup_runner  # noqa: E402

REASON = "dev AWS SSO token expired (profile substra); the ticket says stop"
BRANCH = "773-x"
RUN_ID = "20261209T000001Z-ticket-773-1"


def _make_run(root: pathlib.Path, done_phases: int = 2) -> None:
    run_dir = root / ".context" / "runs" / RUN_ID
    run_dir.mkdir(parents=True)
    record = {
        "schema_version": 1,
        "ticket": 773,
        "github_repo": "o/r",
        "pr_base": "origin/main",
        "flags": [],
        "phase_state": {f"phase{n}": "success" for n in range(1, done_phases + 1)},
        "artifact_hashes": {},
    }
    (run_dir / "run.json").write_text(json.dumps(record))


def _shell(argv: list[str], **_k: Any) -> Any:
    out = BRANCH + "\n" if argv[:3] == ["git", "branch", "--show-current"] else ""
    return SimpleNamespace(returncode=0, stdout=out, stderr="")


def _run_pickup(
    root: pathlib.Path, output: dict[str, Any], prompts: list[str] | None = None
) -> dict[str, Any]:
    """Run the pickup runner with a child that writes `output` as implement.json."""

    def launch(
        prompt: pathlib.Path, _cwd: pathlib.Path, log: pathlib.Path, *_a: Any, **_k: Any
    ) -> dict[str, Any]:
        if prompts is not None:
            prompts.append(prompt.read_text())
        log.write_text(json.dumps({"type": "result", "is_error": False}) + "\n")
        (log.parent / "implement.json").write_text(json.dumps(output))
        return {"session_id": "s1", "timed_out": False}

    result, _ = pickup_runner.run(RUN_ID, cwd=root, launch=launch, run_shell=_shell)
    return result


def _blocked_output() -> dict[str, Any]:
    return {"branch": BRANCH, "pr_url": None, "error": REASON}


def test_step_error_halts_blocked_with_text(tmp_path: pathlib.Path) -> None:
    """A step output with `"error": "<text>"` halts as `blocked:<step>` and the hint contains `<text>`."""  # noqa: E501
    _make_run(tmp_path)
    result = _run_pickup(tmp_path, _blocked_output())
    assert result["halt_reason"] == "blocked:implement"
    assert REASON in result["hint"]


def test_epic_status_and_halt_line_show_text(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`epic_runner.py status --epic <N>` and the epic log halt line show that text."""
    monkeypatch.chdir(tmp_path)
    plugin = tmp_path / "tp" / "1.0"
    (plugin / "scripts").mkdir(parents=True)
    (plugin / "scripts" / "pickup_runner.py").write_text("p.add_argument('--new')\n")
    (plugin / "skills" / "ticket-pickup").mkdir(parents=True)
    (plugin / "skills" / "ticket-pickup" / "SKILL.md").write_text("--base <ref>\n")
    (tmp_path / "plan.json").write_text(
        json.dumps({"epic": 700, "repo": "o/r", "order": [773]})
    )

    def launch(
        argv: list[str], _timeout: float, _log_dir: pathlib.Path
    ) -> dict[str, Any]:
        out: dict[str, Any]
        if argv[2] == "preflight":
            out = {"ok": True, "usage_verdict": "ok", "max_run_minutes": 600}
        elif argv[2] == "status":
            out = pickup_runner.status(RUN_ID, context_dir=str(tmp_path / ".context"))
        else:
            _make_run(tmp_path)
            out = _run_pickup(tmp_path, _blocked_output())
        return {"code": 0, "stdout": json.dumps(out) + "\n", "timed_out": False}

    def shell(cmd: list[str]) -> str:
        if cmd[:3] == ["gh", "issue", "develop"] and "--list" in cmd:
            return f"{BRANCH}\n"
        if cmd[:3] == ["git", "branch", "--show-current"]:
            return f"{BRANCH}\n"
        return ""

    deps = epic_runner.Deps(
        run_shell=shell,
        drift_run=lambda _cmd: (0, ""),
        launch=launch,
        skill_glob=str(tmp_path / "tp/*/skills/ticket-pickup/SKILL.md"),
    )
    result, _ = epic_runner.run(
        "plan.json", node_timeout=None, session_limit=25, weekly_limit=5, deps=deps
    )
    assert "blocked:implement" in result["message"]
    assert REASON in result["message"]

    shown = epic_runner.status(700, deps=deps)
    assert shown["node_run"]["halt_reason"] == "blocked:implement"
    assert REASON in shown["node_run"]["hint"]


@pytest.mark.parametrize("output", [{}, {"branch": BRANCH}])
def test_malformed_output_stays_invalid_output(
    tmp_path: pathlib.Path, output: dict[str, Any]
) -> None:
    """A step output that is really malformed (no `error`, missing fields) still halts as `invalid-output:<step>`."""  # noqa: E501
    _make_run(tmp_path)
    result = _run_pickup(tmp_path, output)
    assert result["halt_reason"] == "invalid-output:implement"


@pytest.mark.parametrize("done_phases", [1, 2, 3])
def test_phase_prompts_document_error(tmp_path: pathlib.Path, done_phases: int) -> None:
    """Phase prompts tell the child to write `error` when it stops on purpose."""
    _make_run(tmp_path, done_phases)
    prompts: list[str] = []
    _run_pickup(tmp_path, _blocked_output(), prompts)
    assert prompts
    assert '{"error":' in prompts[0]
