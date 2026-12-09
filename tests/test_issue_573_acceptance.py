"""Acceptance tests for #573: provenance prose cut from Phases 4-6."""

from __future__ import annotations

import re

from tests._ticket_pickup_text import ticket_pickup_text


def _span() -> list[str]:
    lines = ticket_pickup_text().splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("## Phase 4"))
    end = next(i for i, ln in enumerate(lines) if ln.startswith("## Terminal summary"))
    return lines[start:end]


def test_no_provenance_strings_in_span():
    """`grep -cE 'T[0-9], issue #|has not landed as of this ticket'` on SKILL.md is
    `0` for lines within the span."""
    pattern = re.compile(r"T[0-9], issue #|has not landed as of this ticket")
    hits = [ln for ln in _span() if pattern.search(ln)]
    assert hits == []
