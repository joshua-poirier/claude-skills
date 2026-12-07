"""Acceptance tests for #573: provenance prose cut from Phases 4-6."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "ticket-pickup" / "skills" / "ticket-pickup" / "SKILL.md"


def _span() -> list[str]:
    lines = SKILL.read_text(encoding="utf-8").splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("## Phase 4"))
    end = next(i for i, ln in enumerate(lines) if ln.startswith("## Terminal summary"))
    return lines[start:end]


def test_no_provenance_strings_in_span():
    """`grep -cE 'T[0-9], issue #|has not landed as of this ticket'` on SKILL.md is `0` for lines within the span."""
    pattern = re.compile(r"T[0-9], issue #|has not landed as of this ticket")
    hits = [ln for ln in _span() if pattern.search(ln)]
    assert hits == []
