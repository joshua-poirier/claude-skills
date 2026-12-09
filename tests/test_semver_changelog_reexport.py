"""Content guard for the reviewer-architecture semver CHANGELOG re-export check.

Issue #69. Pins the prompt guidance that flags a missing
`### Changed -> **Breaking:**` CHANGELOG entry when a public re-export is redirected
in a strict-semver package, and asserts the finding maps to the existing
`architecture-api-contract-violation` slug with no new category added.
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
    """Return the body of the '### <heading>' subsection, or '' if not found.

    Bounded only by the next '## ' heading so a '---' rule inside the subsection
    does not truncate the body.
    """
    parts = re.split(r"(?m)^### ", text)
    for part in parts:
        if part.lower().startswith(heading.lower()):
            return re.split(r"(?m)^## ", part)[0]
    return ""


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
    assert "strict semver" in section.lower(), (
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
    assert re.search(r"not\W+`?__init__\.py`?", section, re.IGNORECASE), (
        "the check must state the finding is filed at CHANGELOG.md, NOT __init__.py "
        "(issue #69)"
    )


def test_check_specifies_high_severity() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    assert "high" in section.lower(), "the check must specify high severity (issue #69)"


def test_check_maps_to_existing_api_contract_slug() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    assert "architecture-api-contract-violation" in section, (
        "the check must map findings to the existing "
        "architecture-api-contract-violation "
        "category — no new slug (issue #69)"
    )


def test_check_has_do_not_flag_guardrails() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    assert "Do NOT flag" in section, (
        "the check must include a 'Do NOT flag' false-positive guardrail list "
        "(issue #69)"
    )


def test_check_guards_against_non_semver_and_new_exports() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    assert re.search(r"not\W+declare", section, re.IGNORECASE), (
        "guardrails must state the check does not fire when the package does not "
        "declare "
        "strict semver (issue #69)"
    )
    assert re.search(
        r"new\b.*\bexport|brand.new|newly.added|added.*not.*redirect|not.*redirect",
        section,
        re.IGNORECASE,
    ), "guardrails must state the check does not fire for brand-new exports (issue #69)"


def test_check_includes_worked_example() -> None:
    section = _extract_subsection(_read(ARCHITECTURE), SUBSECTION_HEADING)
    assert section, f"### {SUBSECTION_HEADING} subsection not found"
    assert re.search(r"worked example", section, re.IGNORECASE), (
        "the check must include a worked example (before/after re-export scenario) "
        "(issue #69)"
    )
    assert re.search(
        r"__init__\.py.*CHANGELOG|CHANGELOG.*__init__\.py",
        section,
        re.DOTALL | re.IGNORECASE,
    ), (
        "the worked example must reference both the entry module and CHANGELOG.md "
        "(issue #69)"
    )


def test_no_new_category_slug_added_to_vocabulary() -> None:
    domains = _read(DOMAINS)
    assert "architecture-api-contract-violation" in domains, (
        "architecture-api-contract-violation must already exist in reviewer-domains.md"
    )
    for forbidden in (
        r"semver[_-]changelog",
        r"changelog[_-]breaking",
        r"missing[_-]breaking",
    ):
        assert not re.search(r"\b" + forbidden + r"\b", domains), (
            f"issue #69 requires NO new slug; found '{forbidden}' variant in "
            "reviewer-domains.md"
        )


def test_meta_critic_unchanged_no_new_semver_slug() -> None:
    meta = _read(META_CRITIC)
    for forbidden in (
        r"semver[_-]changelog",
        r"changelog[_-]breaking",
        r"missing[_-]breaking",
    ):
        assert not re.search(r"\b" + forbidden + r"\b", meta), (
            f"issue #69 requires NO new slug; found '{forbidden}' variant in "
            "meta-critic.md"
        )
