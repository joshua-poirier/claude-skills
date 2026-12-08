"""Content guard for the emit_metrics.py wiring in SKILL.md (issue #597)."""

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


def test_skill_invokes_emit_metrics_as_runnable_command() -> None:
    assert re.search(r"python3 .*emit_metrics\.py", _read())


def test_skill_no_longer_imports_run_metrics_inline() -> None:
    assert "from run_metrics import" not in _read()


def test_emit_command_uses_quoted_heredoc() -> None:
    assert re.search(r"emit_metrics\.py.*<<'JSON'", _read())


def test_emit_root_is_reviewed_repo() -> None:
    assert re.search(
        r'emit_metrics\.py" --root "\$\(git rev-parse --show-toplevel\)"', _read()
    )


def test_integrity_fields_named_under_emit_run_metrics() -> None:
    section = _read().split("## Emit run metrics", 1)[1].split("\n## ", 1)[0]
    assert "violated_agent" in section and "integrity_reasons" in section
