"""Content guard for the validate_verdicts.py wiring in SKILL.md (issue #522)."""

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


def _read() -> str:
    assert SKILL_MD.is_file(), f"expected file missing: {SKILL_MD}"
    return SKILL_MD.read_text(encoding="utf-8")


def test_skill_invokes_validate_verdicts_as_runnable_command() -> None:
    assert re.search(r"python3 .*validate_verdicts\.py", _read())


def test_skill_prints_unsupported_rejection_warning() -> None:
    assert "Warning: <N> rejected verdict(s) without supporting evidence" in _read()


def test_skill_snapshots_plan_before_revision() -> None:
    text = _read()
    assert "plan-pre-revision.md" in text
    assert "mkdir -p" in text
    assert "rm -f" in text
    assert "verdicts-for-validation.json" in text


def test_emit_run_metrics_records_verdict_detail() -> None:
    text = _read()
    heading = re.search(r"^## Emit run metrics", text, re.M)
    assert heading, "SKILL.md must keep the '## Emit run metrics' heading"
    section = text[heading.start() :]
    assert "verdict_detail" in section
    assert "unsupported_rejections" in section


def test_skill_validates_against_ledger() -> None:
    text = _read()
    heading = re.search(r"^### Validate verdicts", text, re.M)
    assert heading, "SKILL.md must keep the '### Validate verdicts' section"
    section = text[heading.start() :].split("\n## ", 1)[0]
    for flag in ("--ledger", "--run-json", "--summary-out"):
        assert flag in section


def test_cp_failure_skips_only_the_evidence_check() -> None:
    text = _read()
    heading = re.search(r"^### Validate verdicts", text, re.M)
    assert heading, "SKILL.md must keep the '### Validate verdicts' section"
    section = text[heading.start() :].split("\n## ", 1)[0]
    assert "--skip-evidence" in section
    assert "or the snapshot `cp` failed" not in section
