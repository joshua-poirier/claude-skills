"""Acceptance tests for #572: provenance prose cut from Steps 1-3 and Phases 1-3."""

from __future__ import annotations

import re

from tests._ticket_pickup_text import ticket_pickup_text


def _span() -> list[str]:
    lines = ticket_pickup_text().splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("## Step 1"))
    end = next(i for i, ln in enumerate(lines) if ln.startswith("## Phase 4"))
    return lines[start:end]


def test_no_provenance_strings_in_span():
    """`grep -cE 'T[0-9], issue #|has not landed as of this ticket'` is `0` for lines
    within the span."""
    pattern = re.compile(r"T[0-9], issue #|has not landed as of this ticket")
    hits = [ln for ln in _span() if pattern.search(ln)]
    assert hits == []
