"""Content guard for the out-of-scope change check (issue #170).

The check lives in the generalist prompt and one vocabulary row. Example wording
is deliberately not asserted.
"""

from __future__ import annotations

import re
from pathlib import Path

AR = Path(__file__).resolve().parent.parent / "adversarial-review"
GENERALIST = AR / "agents" / "reviewer-generalist.md"
DOMAINS = AR / "references" / "reviewer-domains.md"
SLUG = "maintainability-out-of-scope-change"
HEADING = "## Out-of-Scope Change Detection (when present) {#out-of-scope-change}"


def _section() -> str:
    text = GENERALIST.read_text(encoding="utf-8")
    m = re.search(
        rf"^{re.escape(HEADING)}$(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL
    )
    assert m, "missing out-of-scope change section"
    return " ".join(m.group(1).split())  # unwrap hard-wrapped lines


def test_section_keys_on_stated_scope_and_skips_without_it() -> None:
    body = _section()
    assert "diff.acceptance_criteria" in body
    assert "pr_context" in body
    assert "no stated scope" in body  # skip clause: nothing to compare against
    assert "Phase D" in body  # skip clause: micro-diff of implementer fixes
    assert "outranks" in body  # acceptance_criteria beats a vague pr_context


def test_deletions_rank_above_other_changes_and_slug_used() -> None:
    body = _section()
    assert SLUG in body
    assert "`high`" in body  # deletions/weakenings of existing config
    assert "Do NOT flag" in body
    assert (
        "always flagged unless" in body
    )  # broad wording can't hide a protection removal
    assert "is not exempt unless" in body  # weakened test assertions are not exempted
    assert "removes or loosens an existing assertion" in body  # not any edit
    assert "removes, disables, or weakens" in body  # in-scope wiring is not `high`
    assert "whose only new target is an in-scope new construct" in body
    assert "cannot be ruled out" in body  # `-` lines are not in the payload
    assert "`low`" not in body  # no pure-addition tier


def test_additions_exempt_per_line_range_and_implementer_fixes_exempt() -> None:
    body = _section()
    assert "new_file" in body  # newly added files are additions
    assert "per line range, not per hunk" in body  # merged hunks can't hide a removal
    assert "implementer_changes_this_round" in body  # curated-finding fixes exempt


def test_candidates_confirmed_against_raw_diff_and_deleted_files_covered() -> None:
    body = _section()
    # context lines next to a protected block must not flag a pure addition
    assert "git diff <diff.base_ref> -- <path>" in body
    assert "Unchanged context lines" in body
    assert 'side: "old"' in body  # whole-file deletions are visible and anchorable
    assert "-- <renamed_from> <path>" in body  # renames: else git shows file as new
    rule1 = GENERALIST.read_text(encoding="utf-8")
    assert "**Exception — out-of-scope raw-diff confirmation:**" in rule1


def test_slug_registered_in_vocabulary() -> None:
    # The guidance-section slug itself is pinned by test_guidance_section_slugs.py.
    assert f"`{SLUG}`" in DOMAINS.read_text(encoding="utf-8")
