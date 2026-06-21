"""Content guard for the reviewer-architecture semver CHANGELOG re-export check (issue #69).

When a diff redirects a public re-export (an existing exported name now resolves to a
different module or class) inside a package that declares strict semver, the architecture
reviewer must flag a missing `### Changed -> **Breaking:**` CHANGELOG entry. The check
lives in a prompt spec, so this test pins the guidance against edits.

Issue #69 requires the finding to map to the EXISTING `architecture-api-contract-violation`
root-cause category with no new slug. Because reviewers do not emit categories (meta-critic
assigns them), we verify the mapping by (a) confirming the guidance names that existing slug,
and (b) asserting no new category slug was added to the controlled vocabulary or meta-critic.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ARCHITECTURE = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-architecture.md"
DOMAINS = REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"
META_CRITIC = REPO_ROOT / "adversarial-review" / "agents" / "meta-critic.md"

SUBSECTION_HEADING = "Semver CHANGELOG Re-export Check"


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def _extract_subsection(text: str, heading: str) -> str:
    r"""Return the body of the '### <heading>' subsection, or '' if not found.

    Splits on '### ' boundaries so assertions target only the relevant subsection
    and cannot be satisfied by an unrelated occurrence elsewhere in the file.

    NOTE: This intentionally deviates from the tests/test_cli_flag_comment_accuracy.py
    precedent, which splits the subsection body on r"(?m)^(?:## |---\s*$)".  That
    pattern treats a bare '---' horizontal rule as a subsection boundary, which would
    silently truncate the body if a thematic break is inserted inside the subsection.
    Here we split only on '## ' section headings so horizontal rules inside the
    subsection are not treated as boundaries.  Do NOT "fix" this back to match the
    precedent — the difference is intentional.
    """
    parts = re.split(r"(?m)^### ", text)
    for part in parts:
        if part.lower().startswith(heading.lower()):
            return re.split(r"(?m)^## ", part)[0]
    return ""


def test_architecture_has_semver_changelog_scope_bullet() -> None:
    text = _read(ARCHITECTURE)
    assert re.search(r"semver changelog", text, re.IGNORECASE), (
        "reviewer-architecture.md must add a semver CHANGELOG Scope bullet (issue #69)"
    )


def test_architecture_has_semver_changelog_subsection() -> None:
    text = _read(ARCHITECTURE)
    section = _extract_subsection(text, SUBSECTION_HEADING)
    assert section, (
        f"### {SUBSECTION_HEADING} subsection not found in reviewer-architecture.md (issue #69)"
    )


def test_check_names_init_re_export_redirect() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    assert "__init__.py" in section, (
        "the check must reference __init__.py as the public-entry module (issue #69)"
    )
    assert re.search(r"re-?export", section, re.IGNORECASE), (
        "the check must describe a redirected re-export (issue #69)"
    )
    assert "redirect" in section.lower(), (
        "the check must describe redirecting an existing public name (issue #69)"
    )


def test_check_requires_strict_semver_condition() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    assert "strict semver" in section.lower(), (  # pins concept, not exact phrasing — 'follows strict semver', 'declares strict semver', etc. all satisfy this
        "the check must be scoped to packages that declare strict semver (issue #69)"
    )


def test_check_requires_breaking_changed_changelog_entry() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    assert "### Changed" in section, (
        "the check must reference the `### Changed` CHANGELOG heading (issue #69)"
    )
    assert "Breaking" in section, (
        "the check must reference the **Breaking:** CHANGELOG entry marker (issue #69)"
    )


def test_check_files_finding_at_changelog_not_init() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    assert "CHANGELOG.md" in section, (
        "the check must name CHANGELOG.md as the finding location (issue #69)"
    )
    # The guidance must explicitly direct the finding to CHANGELOG.md, NOT __init__.py.
    assert re.search(r"not\W+`?__init__\.py`?", section, re.IGNORECASE), (  # pins concept, not exact wording — tolerates bold markers like **NOT**
        "the check must state the finding is filed at CHANGELOG.md, NOT __init__.py (issue #69)"
    )


def test_check_specifies_high_severity() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    assert "high" in section.lower(), (
        "the check must specify high severity (issue #69)"
    )


def test_check_maps_to_existing_api_contract_slug() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    assert "architecture-api-contract-violation" in section, (
        "the check must map findings to the existing architecture-api-contract-violation "
        "category — no new slug (issue #69)"
    )


def test_check_has_do_not_flag_guardrails() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    assert "Do NOT flag" in section, (
        "the check must include a 'Do NOT flag' false-positive guardrail list (issue #69)"
    )


def test_check_guards_against_non_semver_and_new_exports() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    # Must NOT fire for non-semver packages.
    assert re.search(r"not\W+declare", section, re.IGNORECASE), (  # pins concept, not exact wording — tolerates bold markers like **not**
        "guardrails must state the check does not fire when the package does not declare "
        "strict semver (issue #69)"
    )
    # Must NOT fire for brand-new exports (those belong under ### Added).
    # Pins the concept (new/added exports excluded) not any specific phrasing.
    assert re.search(r"new\b.*\bexport|brand.new|newly.added|added.*not.*redirect|not.*redirect", section, re.IGNORECASE), (
        "guardrails must state the check does not fire for brand-new exports (issue #69)"
    )


def test_check_includes_worked_example() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    # Checks that a before/after re-export worked example is present, without
    # pinning specific class names — any illustrative identifiers satisfy the requirement.
    assert re.search(r"worked example", section, re.IGNORECASE), (
        "the check must include a worked example (before/after re-export scenario) (issue #69)"
    )
    assert re.search(r"__init__\.py.*CHANGELOG|CHANGELOG.*__init__\.py", section, re.DOTALL | re.IGNORECASE), (
        "the worked example must reference both the entry module and CHANGELOG.md (issue #69)"
    )


def test_no_new_category_slug_added_to_vocabulary() -> None:
    domains = _read(DOMAINS)
    assert "architecture-api-contract-violation" in domains, (
        "architecture-api-contract-violation must already exist in reviewer-domains.md"
    )
    for forbidden in (r"semver[_-]changelog", r"changelog[_-]breaking", r"missing[_-]breaking"):
        assert not re.search(r"\b" + forbidden + r"\b", domains), (
            f"issue #69 requires NO new slug; found '{forbidden}' variant in reviewer-domains.md"
        )


def test_meta_critic_unchanged_no_new_semver_slug() -> None:
    meta = _read(META_CRITIC)
    for forbidden in (r"semver[_-]changelog", r"changelog[_-]breaking", r"missing[_-]breaking"):
        assert not re.search(r"\b" + forbidden + r"\b", meta), (
            f"issue #69 requires NO new slug; found '{forbidden}' variant in meta-critic.md"
        )
