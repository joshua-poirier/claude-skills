"""Content guard for the reviewer-generalist cross-workspace CSS content-scanning
gap scope (issue #260).

The generalist reviewer must flag diffs that import components from a sibling
workspace package into an app whose Tailwind v4 `@source` / Tailwind v3 `content`
/ UnoCSS config does not cover that package's source tree — the imported
components' utility classes get purged from the production build and render
unstyled. The check lives in a prompt spec, so this test pins the guidance
against edits, mirroring tests/test_cli_flag_comment_accuracy.py (issue #202).

Issue #260 requires a NEW controlled-vocabulary slug (no existing slug describes
a build-time content-scanning omission), so this suite also asserts the new slug
is registered in reviewer-domains.md.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GENERALIST = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-generalist.md"
DOMAINS = REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"

NEW_SLUG = "correctness-css-content-scan-gap"


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def _extract_subsection(text: str, heading: str) -> str:
    """Return the body of the '### <heading>' subsection, or '' if not found.

    Splits on '### ' boundaries so assertions target only the relevant subsection
    and cannot be satisfied by an unrelated occurrence elsewhere in the file.
    """
    parts = re.split(r"(?m)^### ", text)
    for part in parts:
        if part.lower().startswith(heading.lower()):
            return re.split(r"(?m)^(?:## |---\s*$)", part)[0]
    return ""


def test_generalist_has_scope_bullet() -> None:
    text = _read(GENERALIST)
    assert re.search(r"cross-workspace css content-scanning gap", text, re.IGNORECASE), (
        "reviewer-generalist.md must add a 'Cross-workspace CSS content-scanning "
        "gap' Scope bullet (issue #260)"
    )


def test_generalist_has_subsection() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Cross-Workspace CSS Content-Scanning Gap")
    assert section, (
        "### Cross-Workspace CSS Content-Scanning Gap subsection not found in "
        "reviewer-generalist.md (issue #260)"
    )


def test_generalist_names_content_scanning_tools() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Cross-Workspace CSS Content-Scanning Gap")
    assert section, "subsection not found"
    for token in ("@source", "tailwindcss", "UnoCSS", "content"):
        assert token in section, (
            f"reviewer-generalist.md must reference '{token}' in the "
            f"Cross-Workspace CSS Content-Scanning Gap subsection (issue #260)"
        )


def test_generalist_has_read_carveout() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Cross-Workspace CSS Content-Scanning Gap")
    assert section, "subsection not found"
    assert "carve-out" in section.lower(), (
        "the subsection must describe the read carve-out permitting the reviewer "
        "to inspect the consuming app's CSS/config outside the diff (issue #260)"
    )


def test_rule1_lists_css_content_scan_exception() -> None:
    text = _read(GENERALIST)
    assert re.search(
        r"Exception — cross-workspace CSS content-scanning gap", text
    ), (
        "Rule 1's exception list must add a 'cross-workspace CSS "
        "content-scanning gap' entry (issue #260)"
    )


def test_generalist_has_do_not_flag_list() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Cross-Workspace CSS Content-Scanning Gap")
    assert section, "subsection not found"
    assert "Do NOT flag" in section, (
        "the guidance must include a 'Do NOT flag' list of false-positive "
        "guardrails (issue #260)"
    )


def test_generalist_includes_worked_example() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Cross-Workspace CSS Content-Scanning Gap")
    assert section, "subsection not found"
    assert "@substra/ui" in section and "styles.css" in section, (
        "the guidance must include the @substra/ui / styles.css worked example "
        "from issue #260"
    )


def test_generalist_specifies_high_severity() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Cross-Workspace CSS Content-Scanning Gap")
    assert section, "subsection not found"
    assert "`high`" in section, (
        "the guidance must specify high severity (issue #260)"
    )
    assert "`critical`" in section, (
        "the guidance must define when severity escalates to critical, per "
        "ticket #260's 'flag high/critical when missing' criterion (issue #260)"
    )


def test_generalist_maps_to_new_category() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Cross-Workspace CSS Content-Scanning Gap")
    assert section, "subsection not found"
    assert NEW_SLUG in section, (
        f"the guidance must map findings to the new '{NEW_SLUG}' slug (issue #260)"
    )


def test_generalist_location_anchors_to_diff_file() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Cross-Workspace CSS Content-Scanning Gap")
    assert section, "subsection not found"
    assert "location.file" in section, (
        "the guidance must state location.file anchors to the diff file with the "
        "import, not the CSS/config file (issue #260)"
    )
    assert "NOT diff-local" in section or "not diff-local" in section, (
        "the guidance must explicitly carve this check out of the diff-local "
        "default, mirroring Pinned-Dependency API Signature Verification "
        "(issue #260)"
    )


def test_new_slug_registered_in_domains() -> None:
    domains = _read(DOMAINS)
    assert NEW_SLUG in domains, (
        f"reviewer-domains.md must register the new '{NEW_SLUG}' slug (issue #260)"
    )


def test_new_slug_under_correctness_table() -> None:
    domains = _read(DOMAINS)
    # The Correctness table runs from its '## Correctness' heading to the next '---'.
    match = re.search(r"(?ms)^## Correctness\n(.*?)\n---", domains)
    assert match, "Correctness table not found in reviewer-domains.md"
    assert NEW_SLUG in match.group(1), (
        f"'{NEW_SLUG}' must be added to the Correctness table, not another "
        "domain's table (issue #260)"
    )
