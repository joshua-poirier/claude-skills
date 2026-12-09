"""Content guard for the reviewer-generalist config-value-guard scope (issue #63).

The generalist reviewer must check that code reading a multi-value config setting
and acting on a single value has an explicit guard (early return / raised
exception / typer.Exit) for the unsupported values. The check lives in a prompt
spec, so this test pins the guidance against edits.

Issue #63 also requires that the finding map to the EXISTING
`correctness-unhandled-edge-case` root-cause category with no new slug. Because
the generalist does not emit categories (meta-critic assigns them), we verify the
mapping by (a) confirming the guidance phrases the finding as an unhandled edge
case, and (b) asserting no new category slug was added to the controlled
vocabulary or pinned in meta-critic.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GENERALIST = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-generalist.md"
DOMAINS = REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"
META_CRITIC = REPO_ROOT / "adversarial-review" / "agents" / "meta-critic.md"


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def _extract_subsection(text: str, heading: str) -> str:
    """Return the body of the '### <heading>' subsection, or '' if not found.

    Splits on '### ' boundaries so assertions target only the relevant subsection
    and cannot be satisfied by an unrelated occurrence elsewhere in the file. The
    matched part is further bounded at the next '## '-level heading or '---'
    separator so a trailing subsection does not over-capture into following
    sections.
    """
    parts = re.split(r"(?m)^### ", text)
    for part in parts:
        if part.lower().startswith(heading.lower()):
            # Stop at the next ##-level heading or --- separator.
            return re.split(r"(?m)^(?:## |---\s*$)", part)[0]
    return ""


def test_generalist_has_config_value_completeness_scope_bullet() -> None:
    text = _read(GENERALIST)
    # Case-insensitive match to tolerate benign capitalisation or hyphen variants.
    assert re.search(r"config[ -]value completeness", text, re.IGNORECASE), (
        "reviewer-generalist.md must add a 'Config value completeness' Scope bullet "
        "(issue #63)"
    )


def test_generalist_names_the_three_guard_forms() -> None:
    text = _read(GENERALIST)
    # The guard forms the reviewer accepts as satisfying the check.
    assert "early return" in text
    assert "raised exception" in text or "raise" in text
    assert "typer.Exit" in text


def test_generalist_specifies_medium_severity_for_missing_guard() -> None:
    # The guidance subsection must tie the missing-guard finding to medium severity.
    # Uses the section-aware extractor to avoid false positives from unrelated
    # occurrences.
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Config Value Guard Completeness")
    assert section, "### Config Value Guard Completeness subsection not found"
    assert "`medium`" in section or "medium severity" in section.lower(), (
        "the config-value-guard guidance must specify medium severity (issue #63)"
    )


def test_generalist_maps_to_existing_unhandled_edge_case_category() -> None:
    # AC #2: reuse the existing category, signalled by phrasing the finding as an
    # unhandled edge case (the generalist emits no category itself).
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Config Value Guard Completeness")
    assert section, "### Config Value Guard Completeness subsection not found"
    lower = section.lower()
    assert "unhandled-edge-case" in lower or "unhandled edge case" in lower, (
        "guidance must frame the finding as an unhandled edge case so it maps to "
        "the existing correctness-unhandled-edge-case category (issue #63 AC #2)"
    )


def test_generalist_includes_multi_value_example_with_unguarded_value() -> None:
    # AC #3: a worked example showing a multi-value setting, one value handled,
    # no guard for the others. Anchored on SQLiteMetadataStore — a string unique
    # to the Task 3 worked-example subsection and not present in the Scope bullet.
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Config Value Guard Completeness")
    assert section, "### Config Value Guard Completeness subsection not found"
    assert "SQLiteMetadataStore" in section, (
        "guidance must include a worked example showing a multi-value setting with "
        "only one value handled and no guard (issue #63 AC #3)"
    )


def test_generalist_states_diff_local_guardrail() -> None:
    # Anti-false-positive: only flag when the value space is determinable from the
    # diff (Enum / Literal / a comparison naming one value). Assert within the
    # config-value-guard subsection to avoid matching an unrelated 'Literal' elsewhere.
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Config Value Guard Completeness")
    assert section, "### Config Value Guard Completeness subsection not found"
    assert "Literal" in section, (
        "guidance must scope the trigger to value spaces determinable from the diff "
        "(Enum / Literal / explicit value comparison) to bound false positives"
    )


def test_no_new_category_slug_added_to_vocabulary() -> None:
    # AC #2: no new slug. The vocabulary must still carry exactly the existing
    # correctness category and gain no config-specific slug.
    # Uses word-boundary regex to catch hyphen and underscore variants.
    domains = _read(DOMAINS)
    assert "correctness-unhandled-edge-case" in domains
    for forbidden in (
        r"config[_-]value",
        r"config[_-]guard",
        r"unsupported[_-]config[_-]value",
    ):
        assert not re.search(r"\b" + forbidden + r"\b", domains), (
            f"issue #63 requires NO new slug; found '{forbidden}' variant in "
            "reviewer-domains.md"
        )


def test_meta_critic_unchanged_no_new_config_slug() -> None:
    meta = _read(META_CRITIC)
    for forbidden in (
        r"config[_-]value",
        r"config[_-]guard",
        r"unsupported[_-]config[_-]value",
    ):
        assert not re.search(r"\b" + forbidden + r"\b", meta), (
            f"issue #63 requires NO new slug; found '{forbidden}' variant in "
            "meta-critic.md"
        )
