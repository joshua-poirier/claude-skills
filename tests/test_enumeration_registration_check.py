"""Content guard for the Enumeration Registration Check prompt content (issue #287).

Pins the prose in reviewer-architecture.md's `### Enumeration Registration Check`
(level-3 heading, primary check) and reviewer-generalist.md's `## CI Enumeration
Registration (Secondary Net)` (level-2 heading, secondary net) so future edits cannot
silently drop the trigger condition, the hardcoded-reference idioms, the false-positive
guardrails, the mapped root_cause_category slug, or the Rule 1/Rule 2 carve-out wiring.
The two files intentionally use different heading levels for their respective sections
(see issue #287 / PR #300) — this test's helper accepts the marker as a parameter rather
than assuming both are the same level.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ARCHITECTURE = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-architecture.md"
GENERALIST = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-generalist.md"
DOMAINS = REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"

ARCHITECTURE_HEADING = "Enumeration Registration Check"
GENERALIST_HEADING = "CI Enumeration Registration (Secondary Net)"


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def _extract_subsection(text: str, heading: str, marker: str = "###") -> str:
    """Return the body of the '<marker> <heading>' subsection, or '' if not found.

    Splits on the given heading marker (e.g. '###' or '##'). When marker is '###',
    the match is additionally bounded by the next '## ' heading so a same-level '##'
    section boundary (one level up) does not get swallowed into the subsection body.
    When marker is '##', the split on '## ' already bounds the section — no further
    trimming needed.
    """
    parts = re.split(rf"(?m)^{re.escape(marker)} ", text)
    for part in parts:
        if part.lower().startswith(heading.lower()):
            if marker == "###":
                return re.split(r"(?m)^## ", part)[0]
            return part
    return ""


def _architecture_section() -> str:
    return _extract_subsection(_read(ARCHITECTURE), ARCHITECTURE_HEADING, marker="###")


def _generalist_section() -> str:
    return _extract_subsection(_read(GENERALIST), GENERALIST_HEADING, marker="##")


def test_both_subsections_exist_and_are_non_empty() -> None:
    arch = _architecture_section()
    gen = _generalist_section()
    assert arch, (
        f"### {ARCHITECTURE_HEADING} subsection not found in reviewer-architecture.md"
    )
    assert gen, (
        f"## {GENERALIST_HEADING} subsection not found in reviewer-generalist.md"
    )


def test_both_state_the_trigger_condition() -> None:
    for section, name in (
        (_architecture_section(), "architecture"),
        (_generalist_section(), "generalist"),
    ):
        assert section, f"{name} section not found"
        for root in ("plugins/", "packages/", "services/", "modules/"):
            assert root in section, (
                f"{name} section must name '{root}' as a category root (issue #287)"
            )
        assert re.search(
            r"new\b.{0,20}\btop-level\b.{0,20}\bdirectory\b", section, re.IGNORECASE
        ), (
            f"{name} section must describe the trigger as a new top-level directory "
            "(issue #287)"
        )
        assert re.search(r"pre-?existing sibling", section, re.IGNORECASE), (
            f"{name} section must require at least one pre-existing sibling directory "
            "(issue #287)"
        )


def test_both_name_a_hardcoded_reference_idiom_beyond_the_worked_example_pair() -> None:
    for section, name in (
        (_architecture_section(), "architecture"),
        (_generalist_section(), "generalist"),
    ):
        assert section, f"{name} section not found"
        assert re.search(r"paths-filter", section, re.IGNORECASE), (
            f"{name} section must still name the paths-filter idiom from the worked "
            "example (issue #287)"
        )
        assert re.search(r"\bfind\b", section), (
            f"{name} section must still name the find-based discovery idiom (issue "
            "#287)"
        )
        assert re.search(r"matrix leg", section, re.IGNORECASE), (
            f"{name} section must name a CI matrix leg as an additional "
            "hardcoded-reference idiom "
            "beyond paths-filter/find (issue #287)"
        )
        assert re.search(r"reusable[- ]workflow", section, re.IGNORECASE), (
            f"{name} section must name a reusable-workflow call as an additional "
            "hardcoded-reference "
            "idiom beyond paths-filter/find (issue #287)"
        )


def test_both_include_do_not_flag_guardrails() -> None:
    for section, name in (
        (_architecture_section(), "architecture"),
        (_generalist_section(), "generalist"),
    ):
        assert section, f"{name} section not found"
        assert "Do NOT flag" in section, (
            f"{name} section must include a 'Do NOT flag' false-positive guardrail "
            "list (issue #287)"
        )


def test_architecture_section_names_codeowners_and_a_workspace_manifest() -> None:
    section = _architecture_section()
    assert section, "architecture section not found"
    assert "CODEOWNERS" in section, (
        "architecture section must name CODEOWNERS as an enumeration surface (issue "
        "#287)"
    )
    manifest_formats = (
        "pyproject.toml",
        "package.json",
        "pnpm-workspace.yaml",
        "Cargo.toml",
    )
    assert any(fmt in section for fmt in manifest_formats), (
        "architecture section must name at least one workspace-manifest format "
        f"({', '.join(manifest_formats)}) (issue #287)"
    )


def test_domains_has_the_missing_registration_row() -> None:
    domains = _read(DOMAINS)
    assert "architecture-missing-registration" in domains, (
        "reviewer-domains.md must define architecture-missing-registration (issue #287)"
    )


def test_agent_sections_reference_the_shared_slug() -> None:
    # Both checks map to the single architecture-missing-registration slug so the
    # meta-critic's pinned-category rule collapses duplicate findings from the two
    # reviewers into one canonical_key / ledger entry.
    for section, name in (
        (_architecture_section(), "architecture"),
        (_generalist_section(), "generalist"),
    ):
        assert section, f"{name} section not found"
        assert "architecture-missing-registration" in section, (
            f"reviewer-{name}.md's section must map its finding to "
            "architecture-missing-registration "
            "(issue #287)"
        )


def test_carve_out_wiring_is_registered_in_the_rules() -> None:
    # The check's repo-read carve-outs must stay registered where the diff-only rules
    # are enumerated — deleting either exception would leave the file
    # self-contradictory.
    arch = _read(ARCHITECTURE)
    gen = _read(GENERALIST)
    meta = _read(REPO_ROOT / "adversarial-review" / "agents" / "meta-critic.md")
    assert "The first exception is the Enumeration Registration Check" in arch, (
        "reviewer-architecture.md Rule 2 must register the Enumeration Registration "
        "Check "
        "carve-out (issue #287) — wording is 'first exception' since issue #302 added "
        "a "
        "second exception (prompt-content review mode) to the same rule"
    )
    assert "**Exception — CI enumeration registration:**" in gen, (
        "reviewer-generalist.md Rule 1 must register the CI enumeration registration "
        "carve-out (issue #287)"
    )
    assert 'root_cause_category = "architecture-missing-registration"' in meta, (
        "meta-critic.md must pin architecture-missing-registration for "
        "enumeration-registration "
        "findings so duplicates from the two reviewers collapse to one canonical_key "
        "(issue #287)"
    )
    # Rule 4's blanket "Do NOT report architecture findings" must carry the exception,
    # or a rule-literal generalist would suppress its own architecture-slugged finding.
    assert gen.count("slug vocabulary") >= 2, (
        "reviewer-generalist.md must state in both its scope list and Rule 4 that the "
        "architecture-missing-registration slug does not make the secondary-net "
        "finding "
        "out-of-scope (issue #287)"
    )
