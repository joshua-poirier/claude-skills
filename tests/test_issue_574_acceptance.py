"""Acceptance tests for #574.

ticket-pickup SKILL.md is a dispatcher over phase files.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = REPO_ROOT / "ticket-pickup" / "skills" / "ticket-pickup"
sys.path.insert(0, str(REPO_ROOT / "ticket-pickup" / "scripts"))

from run_state import init_run, main, update_phase  # noqa: E402


def _next(run_dir: Path) -> str:
    return json.loads(_cli(run_dir))["next"]


def _cli(run_dir: Path) -> str:
    import io
    from contextlib import redirect_stdout

    buf = io.StringIO()
    with redirect_stdout(buf):
        assert main(["current-phase", "--run-dir", str(run_dir)]) == 0
    return buf.getvalue().strip().splitlines()[-1]


def test_skill_md_references_phase_files_and_current_phase():
    """SKILL.md contains `${CLAUDE_SKILL_DIR}/phases/` and `current-phase`,
    and still contains the literal `--base <ref>`."""
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert "${CLAUDE_SKILL_DIR}/phases/" in skill
    assert "current-phase" in skill
    assert "--base <ref>" in skill


def test_current_phase_fresh_run_is_phase1(tmp_path):
    """`test_run_state.py` covers `current-phase` for a fresh run (`phase1`)."""
    init_run(str(tmp_path), "ticket-pickup", 1, None, "sha")
    assert _next(tmp_path) == "phase1"


def test_current_phase_phase5_started_is_phase5(tmp_path):
    """`test_run_state.py` covers ... phases 1-4 `success` and phase 5
    `started` (`phase5`)."""
    init_run(str(tmp_path), "ticket-pickup", 1, None, "sha")
    for p in ("phase1", "phase2", "phase3archive", "phase4"):
        update_phase(str(tmp_path), p, "success")
    update_phase(str(tmp_path), "phase5", "started")
    assert _next(tmp_path) == "phase5"


def test_current_phase_all_success_is_summary(tmp_path):
    """`test_run_state.py` covers ... all phases `success` (`summary`)."""
    init_run(str(tmp_path), "ticket-pickup", 1, None, "sha")
    for p in ("phase1", "phase2", "phase3archive", "phase4", "phase5", "phase6"):
        update_phase(str(tmp_path), p, "success")
    assert _next(tmp_path) == "summary"


def test_init_records_pr_base_and_flags(tmp_path):
    """A test asserts `run.json` written by `init` contains `pr_base`
    and the flags passed."""
    d = tmp_path / "run"
    rc = main(
        [
            "init",
            "--run-dir",
            str(d),
            "--source",
            "ticket-pickup",
            "--ticket",
            "1",
            "--base-sha",
            "abc",
            "--pr-base",
            "origin/main",
            "--flag",
            "allow-large",
        ]
    )
    run = json.loads((d / "run.json").read_text())
    assert rc == 0
    assert run["pr_base"] == "origin/main"
    assert run["flags"] == ["allow-large"]
