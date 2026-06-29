"""Content guard: reviewer-generalist pinned-dependency API signature check (#235).

The generalist reviewer must verify that a newly added/changed call into a third-party
package or a non-trivial stdlib API matches the API of the **pinned/installed** version
— flagging nonexistent kwargs/positional args/attributes and documented reserved-name
violations (e.g. an `extra={...}` key shadowing a `LogRecord` attribute). The check
lives in a prompt spec, so this test pins the guidance against edits.

Issue #235 requires the finding to map to the EXISTING `correctness-type-mismatch`
root-cause category with no new slug. Because the generalist does not emit categories
(meta-critic assigns them), we verify the mapping by (a) confirming the guidance names
that slug verbatim, and (b) asserting no new category slug was added to the controlled
vocabulary, to meta-critic.md, or to the new subsection itself.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GENERALIST = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-generalist.md"
DOMAINS = REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"
META_CRITIC = REPO_ROOT / "adversarial-review" / "agents" / "meta-critic.md"

# Slug-shaped variants an author might invent for this check. Deliberately require a
# hyphen/underscore separator so prose like "API Signature Verification" (spaces) and
# the heading "Pinned-Dependency API ..." (space before "API") never match.
FORBIDDEN_SLUGS = (
    r"api[_-]signature",
    r"signature[_-]mismatch",
    r"pinned[_-]dependency[_-]api",
)


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def _extract_subsection(text: str, heading: str) -> str:
    """Return the body of the '### <heading>' subsection, or '' if not found.

    Splits on '### ' boundaries so assertions target only the relevant subsection and
    cannot be satisfied by an unrelated occurrence elsewhere in the file. The matched
    part is further bounded at the next '## '-level heading or '---' separator so a
    trailing subsection does not over-capture into following sections.
    """
    parts = re.split(r"(?m)^### ", text)
    for part in parts:
        if part.lower().startswith(heading.lower()):
            return re.split(r"(?m)^(?:## |---\s*$)", part)[0]
    return ""


def _extract_h2_section(text: str, heading: str) -> str:
    """Return the body of the '## <heading>' section, or '' if not found.

    Splits on '## ' (level-2) boundaries only — '### ' subsection headings are not
    consumed (they start with three hashes), so a returned section still contains its
    own subsections but stops at the next level-2 heading.
    """
    parts = re.split(r"(?m)^## ", text)
    for part in parts:
        if part.lower().startswith(heading.lower()):
            return part
    return ""


def test_generalist_has_pinned_dependency_api_scope_bullet() -> None:
    text = _read(GENERALIST)
    # Scope the search to the '## Scope' section only. A full-file search would also
    # match the subsection heading and the Rule 1 exception clause, so deleting the
    # Scope bullet would not fail the test (gen-r1-001).
    scope = _extract_h2_section(text, "Scope")
    assert scope, "## Scope section not found in reviewer-generalist.md"
    # Tolerate hyphen/space/case variants of the phrase ("pinned-dependency API", etc.).
    assert re.search(r"pinned.dependency.API", scope, re.IGNORECASE), (
        "reviewer-generalist.md must add a 'pinned dependency API' Scope bullet (#235)"
    )


def test_generalist_has_signature_verification_subsection() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Pinned-Dependency API Signature Verification")
    assert section, (
        "### Pinned-Dependency API Signature Verification subsection not found in "
        "reviewer-generalist.md (issue #235)"
    )


def test_generalist_names_version_resolution_sources() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Pinned-Dependency API Signature Verification")
    assert section, "subsection not found"
    assert "pyproject.toml" in section, (
        "guidance must resolve the pinned version from pyproject.toml (#235)"
    )
    # Require both the reliable lockfile path and the best-effort installed source
    # (gen-r1-003: an `or` would let either reference be removed silently).
    assert "uv.lock" in section, (
        "guidance must reference the lockfile (uv.lock) for version resolution (#235)"
    )
    assert "site-packages" in section, (
        "guidance must reference the installed source (site-packages) (#235)"
    )


def test_generalist_includes_drop_table_purge_example() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Pinned-Dependency API Signature Verification")
    assert section, "subsection not found"
    assert "drop_table" in section and "purge" in section, (
        "subsection must include the substra #681 example (drop_table / purge) (#235)"
    )


def test_generalist_includes_logrecord_extra_example() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Pinned-Dependency API Signature Verification")
    assert section, "subsection not found"
    assert "extra" in section and "LogRecord" in section, (
        "subsection must include the substra #676 example (extra / LogRecord) (#235)"
    )


def test_generalist_specifies_high_severity() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Pinned-Dependency API Signature Verification")
    assert section, "subsection not found"
    assert "`high`" in section or "high severity" in section.lower(), (
        "the guidance must specify high severity (issue #235 AC)"
    )


def test_generalist_maps_to_correctness_type_mismatch_verbatim() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Pinned-Dependency API Signature Verification")
    assert section, "subsection not found"
    # Verbatim slug required — no loose "type mismatch" fallback (#235; feas-r1-001).
    assert "correctness-type-mismatch" in section, (
        "the guidance must name correctness-type-mismatch verbatim — "
        "no new slug needed (#235)"
    )


def test_generalist_pins_location_anchors_to_diff() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Pinned-Dependency API Signature Verification")
    assert section, "subsection not found"
    assert "location.file" in section and "diff" in section, (
        "the guidance must state that location.file anchors to the diff call site, not "
        "the installed-source path (issue #235; comp-r1-006/risk-005)"
    )


def test_generalist_has_injection_guardrail() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Pinned-Dependency API Signature Verification")
    assert section, "subsection not found"
    assert "untrusted" in section, (
        "the guidance must treat installed package source as untrusted data "
        "(#235; risk-001)"
    )
    # Pin the actionable directive itself, not just the word "untrusted" — the
    # refuse-embedded-instructions arm is the load-bearing control (sec-001).
    assert "directive" in section and "command-like text" in section, (
        "the guidance must instruct the reviewer to ignore directives / command-like "
        "text embedded in installed source (#235; sec-001)"
    )


def test_generalist_pins_individual_do_not_flag_items() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Pinned-Dependency API Signature Verification")
    assert section, "subsection not found"
    # Pin the high-value false-positive protections individually, not just the heading.
    assert "Do NOT flag" in section, (
        "subsection must include a 'Do NOT flag' guardrail list"
    )
    assert "**kwargs" in section, (
        "the **kwargs forwarding guardrail must be present (issue #235; risk-002)"
    )
    assert "do not guess from memory" in section, (
        "the 'do not guess from memory' partial-resolution guardrail must be present "
        "(issue #235; risk-003/comp-r1-008)"
    )


def test_no_new_category_slug_in_generalist_subsection() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Pinned-Dependency API Signature Verification")
    assert section, "subsection not found"
    for forbidden in FORBIDDEN_SLUGS:
        assert not re.search(forbidden, section, re.IGNORECASE), (
            f"issue #235 requires NO new slug; found '{forbidden}' variant in the "
            "reviewer-generalist.md subsection"
        )


def test_no_new_category_slug_added_to_vocabulary() -> None:
    domains = _read(DOMAINS)
    assert "correctness-type-mismatch" in domains, (
        "correctness-type-mismatch must already exist in reviewer-domains.md"
    )
    for forbidden in FORBIDDEN_SLUGS:
        assert not re.search(forbidden, domains, re.IGNORECASE), (
            f"#235 requires NO new slug; found '{forbidden}' in reviewer-domains.md"
        )


def test_meta_critic_unchanged_no_new_signature_slug() -> None:
    meta = _read(META_CRITIC)
    for forbidden in FORBIDDEN_SLUGS:
        assert not re.search(forbidden, meta, re.IGNORECASE), (
            f"#235 requires NO new slug; found '{forbidden}' variant in meta-critic.md"
        )
