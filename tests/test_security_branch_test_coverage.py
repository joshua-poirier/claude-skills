"""Content guard for the reviewer-security branch test-coverage check (issue #215).

The security reviewer must verify that security-critical branches introduced or
modified in the diff are exercised by at least one test, and flag those that are
not. The check lives in a prompt spec, so this test pins the guidance against edits.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SECURITY = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-security.md"
DOMAINS = REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"
META_CRITIC = REPO_ROOT / "adversarial-review" / "agents" / "meta-critic.md"


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def _extract_section(text: str, heading: str) -> str:
    """Return the body of the '## <heading>' section, or '' if not found."""
    parts = re.split(r"(?m)^## ", text)
    for part in parts:
        if part.lower().startswith(heading.lower() + "\n"):
            # stop at the next '## ' heading only — do NOT split on '---'
            # because reviewer-security.md uses '---' between every section
            return re.split(r"(?m)^## ", part)[0]
    return ""


SECTION_HEADING = "Security-Critical Branch Test Coverage"


def test_security_reviewer_has_exact_heading_string() -> None:
    """Precondition: exact '## <heading>' string must be present at the top level.

    This catches heading-level drift (e.g. '### ' instead of '## ') or trailing
    whitespace that would cause _extract_section to return '' silently, masking
    all the content assertions below with an indistinguishable 'section missing'
    message.
    """
    text = _read(SECURITY)
    assert f"## {SECTION_HEADING}\n" in text, (
        f"reviewer-security.md must contain exactly '## {SECTION_HEADING}' "
        f"as a top-level (##) section heading (issue #215)"
    )


def test_security_reviewer_has_branch_coverage_section() -> None:
    section = _extract_section(_read(SECURITY), SECTION_HEADING)
    assert section, (
        f"reviewer-security.md must add a '## {SECTION_HEADING}' section (issue #215)"
    )


def test_section_lists_trigger_branch_categories() -> None:
    section = _extract_section(_read(SECURITY), SECTION_HEADING)
    assert section, "branch-coverage section missing"
    # S_ISREG is a POSIX constant, not a private symbol — safe to pin
    assert "S_ISREG" in section, (
        "branch-coverage section must name S_ISREG as a file mode/type guard example "
        "(issue #215)"
    )
    # fail-closed is a well-known security term, safe to pin
    assert "fail-closed" in section, (
        "branch-coverage section must name fail-closed security error handlers "
        "(issue #215)"
    )
    # For containment boundary checks: assert the CONCEPT, not a private symbol
    # (_within_root is a private function name from one codebase; future impls may
    # use _in_sandbox, _inside_chroot, etc.)
    assert re.search(r"containment|boundary check|traversal", section, re.IGNORECASE), (
        "branch-coverage section must describe containment boundary checks "
        "(do not require a specific private symbol name) (issue #215)"
    )
    assert re.search(r"allowlist|allow-list", section, re.IGNORECASE), (
        "branch-coverage section must name allowlist/path-rejection branches "
        "(issue #215)"
    )


def test_section_specifies_medium_severity() -> None:
    section = _extract_section(_read(SECURITY), SECTION_HEADING)
    assert section, "branch-coverage section missing"
    assert "`medium`" in section, (
        "branch-coverage guidance must specify medium severity (issue #215)"
    )


def test_section_maps_to_new_slug() -> None:
    section = _extract_section(_read(SECURITY), SECTION_HEADING)
    assert section, "branch-coverage section missing"
    assert "missing-test-security-branch" in section, (
        "branch-coverage guidance must reference the missing-test-security-branch "
        "slug (issue #215)"
    )


def test_section_includes_resolve_executable_worked_example() -> None:
    section = _extract_section(_read(SECURITY), SECTION_HEADING)
    assert section, "branch-coverage section missing"
    assert "resolve_executable" in section, (
        "branch-coverage guidance must include the resolve_executable worked example "
        "(issue #215)"
    )


def test_section_permits_test_suite_grep_carveout() -> None:
    section = _extract_section(_read(SECURITY), SECTION_HEADING)
    assert section, "branch-coverage section missing"
    assert re.search(r"\bGrep\b", section), (
        "branch-coverage guidance must permit a Grep carve-out to search the test "
        "suite (issue #215)"
    )


def test_section_anchors_location_to_diff_branch() -> None:
    section = _extract_section(_read(SECURITY), SECTION_HEADING)
    assert section, "branch-coverage section missing"
    assert "location.file" in section, (
        "branch-coverage guidance must require location.file to be the diff branch, "
        "never a test file (issue #215)"
    )


def test_section_has_do_not_flag_guardrails() -> None:
    section = _extract_section(_read(SECURITY), SECTION_HEADING)
    assert section, "branch-coverage section missing"
    assert "Do NOT flag" in section, (
        "branch-coverage guidance must include a 'Do NOT flag' false-positive "
        "guardrail list (issue #215)"
    )


def test_section_is_scoped_to_diff_introduced_branches() -> None:
    section = _extract_section(_read(SECURITY), SECTION_HEADING)
    assert section, "branch-coverage section missing"
    assert re.search(r"introduced or modified|in the diff", section, re.IGNORECASE), (
        "branch-coverage guidance must scope to branches introduced/modified in the "
        "diff, "
        "not a repo-wide sweep (issue #215)"
    )


def test_new_slug_present_in_vocabulary() -> None:
    assert "missing-test-security-branch" in _read(DOMAINS), (
        "missing-test-security-branch must be added to reviewer-domains.md (issue #215)"
    )


def test_meta_critic_pins_new_slug() -> None:
    """The reviewer names `missing-test-security-branch`, so the meta-critic must pin
    it (like the incomplete-Deny and lifecycle slugs) to keep canonical_key stable
    across rounds. Without a pinning rule the meta-critic could re-bucket the finding
    to the generic `maintainability-missing-test`, breaking cross-round dedup
    (issue #215).
    """
    assert "missing-test-security-branch" in _read(META_CRITIC), (
        "meta-critic must pin the missing-test-security-branch category for a stable "
        "canonical_key across rounds (issue #215)"
    )


def test_meta_critic_prefers_security_slug_over_maintainability() -> None:
    """The pinning rule must explicitly direct preference for the security-specific slug
    over the generic maintainability one, so untested security guards are not silently
    re-normalised to maintainability-missing-test (issue #215).
    """
    text = _read(META_CRITIC)
    assert (
        "missing-test-security-branch" in text
        and "maintainability-missing-test" in text
    ), (
        "meta-critic pinning rule must mention both slugs to disambiguate them "
        "(issue #215)"
    )


def test_section_does_not_reference_maintainability_missing_test() -> None:
    """Guard: the new section must not reference maintainability-missing-test as the
    applicable slug, preventing meta-critic re-normalisation of security findings to
    the maintainability category (issue #215).
    """
    section = _extract_section(_read(SECURITY), SECTION_HEADING)
    assert section, "branch-coverage section missing"
    # maintainability-missing-test may appear in a 'Do NOT flag' cross-reference
    # (e.g. 'belongs to the generalist (maintainability-missing-test)') but must not
    # be stated as the slug for THIS finding.
    # The check is: the slug literal must not appear without a qualifying 'generalist'
    # or 'belongs to' context that makes clear it is excluded, not applied.
    assert "root_cause_category: maintainability-missing-test" not in section, (
        "branch-coverage section must not set root_cause_category to "
        "maintainability-missing-test — use missing-test-security-branch (issue #215)"
    )
