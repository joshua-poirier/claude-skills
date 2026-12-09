"""Content guard for the reviewer-generalist bare callable scan scope (issue #70).

The generalist reviewer must walk the full body of system-boundary functions for
bare (unguarded) callables that can raise — not only analyse existing try/except
blocks. The check lives in a prompt spec, so this test pins the guidance against
edits.

Issue #70 requires the finding map to the EXISTING `correctness-error-handling`
root-cause category with no new slug. Because the generalist does not emit
categories (meta-critic assigns them), we verify the mapping by (a) confirming the
guidance names that category, and (b) asserting no new category slug was added to
the controlled vocabulary.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GENERALIST = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-generalist.md"
DOMAINS = REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def _extract_subsection(text: str, heading: str) -> str:
    """Return the body of the '### <heading>' subsection, or '' if not found.

    Splits on '### ' boundaries so assertions target only the relevant subsection
    and cannot be satisfied by an unrelated occurrence elsewhere in the file.

    The secondary split on '## ' or bare '---' stops extraction at the section
    divider that follows Edge Case Guidance (before '## Convention Drift Detection').
    This relies on subsections containing no internal bare '---' lines. The new
    ### Bare Callable Scan subsection must therefore not contain any bare '---'
    lines; a stray divider would silently truncate the extracted text and cause
    content-guard assertions to fail.
    """
    parts = re.split(r"(?m)^### ", text)
    for part in parts:
        if part.lower().startswith(heading.lower()):
            return re.split(r"(?m)^(?:## |---\s*$)", part)[0]
    return ""


def test_generalist_has_bare_callable_scan_scope_bullet() -> None:
    text = _read(GENERALIST)
    assert re.search(r"bare callable", text, re.IGNORECASE), (
        "reviewer-generalist.md must add a 'Bare callable' Scope bullet (issue #70)"
    )


def test_generalist_has_bare_callable_scan_subsection() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Bare Callable Scan")
    assert section, (
        "### Bare Callable Scan subsection not found in reviewer-generalist.md"
    )


def test_generalist_scopes_to_system_boundary() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Bare Callable Scan")
    assert section, (
        "### Bare Callable Scan subsection not found in reviewer-generalist.md"
    )
    assert "system boundary" in section.lower(), (
        "the bare callable scan must scope to system-boundary functions (CLI entry "
        "point, request handler, background task) to limit false positives (issue #70)"
    )


def test_generalist_distinguishes_pre_and_post_workflow() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Bare Callable Scan")
    assert section, (
        "### Bare Callable Scan subsection not found in reviewer-generalist.md"
    )
    assert "pre-workflow" in section.lower(), (
        "the bare callable scan must call out pre-workflow calls (top of function) "
        "(issue #70)"
    )
    assert "post-workflow" in section.lower(), (
        "the bare callable scan must call out post-workflow calls (after the primary "
        "try/except block) — the subtle, easily-overlooked case (issue #70)"
    )


def test_generalist_includes_both_position_example() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Bare Callable Scan")
    assert section, (
        "### Bare Callable Scan subsection not found in reviewer-generalist.md"
    )
    # The worked example must show both positions in one function body.
    # Assert structural intent (PRE- and POST-workflow labels) rather than
    # incidental symbol names, so the test survives example rewordings.
    assert re.search(r"PRE.workflow", section, re.IGNORECASE), (
        "the worked example must label the pre-workflow call position (issue #70)"
    )
    assert re.search(r"POST.workflow", section, re.IGNORECASE), (
        "the worked example must label the post-workflow call position "
        "(after the try/except) (issue #70)"
    )


def test_generalist_specifies_medium_severity() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Bare Callable Scan")
    assert section, (
        "### Bare Callable Scan subsection not found in reviewer-generalist.md"
    )
    assert "medium" in section.lower(), (
        "the bare callable scan guidance must specify medium severity (issue #70)"
    )


def test_generalist_maps_to_correctness_error_handling() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Bare Callable Scan")
    assert section, (
        "### Bare Callable Scan subsection not found in reviewer-generalist.md"
    )
    assert "correctness-error-handling" in section, (
        "the guidance must map findings to the existing correctness-error-handling "
        "category — no new slug needed (issue #70)"
    )


def test_generalist_has_do_not_flag_guardrails() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Bare Callable Scan")
    assert section, (
        "### Bare Callable Scan subsection not found in reviewer-generalist.md"
    )
    assert re.search(r"do not flag", section, re.IGNORECASE), (
        "the bare callable scan guidance must include a 'Do NOT flag' list of "
        "false-positive guardrails (issue #70)"
    )


def test_generalist_states_diff_local_scope_guard() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Bare Callable Scan")
    assert section, (
        "### Bare Callable Scan subsection not found in reviewer-generalist.md"
    )
    assert "diff-local" in section.lower(), (
        "the guidance must state the check is diff-local only — do not grep the repo "
        "(issue #70)"
    )


def test_correctness_error_handling_category_exists() -> None:
    domains = _read(DOMAINS)
    assert "correctness-error-handling" in domains, (
        "correctness-error-handling must already exist in reviewer-domains.md"
    )


def test_no_new_category_slug_added_to_vocabulary() -> None:
    domains = _read(DOMAINS)
    for forbidden in (r"bare[_-]callable", r"unguarded[_-]call", r"missing[_-]handler"):
        assert not re.search(r"\b" + forbidden + r"\b", domains), (
            f"issue #70 requires NO new slug; found '{forbidden}' variant in "
            "reviewer-domains.md"
        )
