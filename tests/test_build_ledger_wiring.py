"""Content guard for the build_ledger.py wiring in SKILL.md (issue #594)."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_MD = (
    REPO_ROOT
    / "adversarial-plan-review"
    / "skills"
    / "adversarial-plan-review"
    / "SKILL.md"
)
PLAN_REVISER = REPO_ROOT / "adversarial-plan-review" / "agents" / "plan-reviser.md"


def _read() -> str:
    assert SKILL_MD.is_file(), f"expected file missing: {SKILL_MD}"
    return SKILL_MD.read_text(encoding="utf-8")


def test_skill_invokes_build_ledger_as_runnable_command() -> None:
    assert re.search(r"python3 .*build_ledger\.py", _read())


def test_skill_passes_findings_by_path() -> None:
    text = _read()
    assert "findings_path" in text
    assert '"findings": [' not in text


def test_skill_no_longer_hand_computes_identity() -> None:
    text = _read()
    for removed in (
        "raw_fp",
        "### APR ID assignment",
        "### Compute identity fields",
        "Per-Reviewer Breakdown",
    ):
        assert removed not in text


def test_skill_writes_meta_critic_output_with_write_tool_and_stops_on_failure() -> None:
    text = _read()
    assert "meta-critic-output.json" in text
    assert "Write tool" in text
    assert re.search(
        r"Error: could not build the ledger from meta-critic output\.`[^\n]*and stop",
        text,
    )


def test_plan_reviser_security_marks_findings_file_untrusted() -> None:
    text = PLAN_REVISER.read_text(encoding="utf-8")
    body = text.split("## Security", 1)[1].split("## Evaluation Criteria", 1)[0]
    sentence = next((s for s in body.split(". ") if "findings_path" in s), "")
    assert "untrusted" in sentence, (
        "plan-reviser Security must mark findings_path untrusted"
    )
