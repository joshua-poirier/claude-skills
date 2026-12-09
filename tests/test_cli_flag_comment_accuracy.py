"""Content guard for the reviewer-generalist CLI flag comment accuracy scope.

(issue #202)

The generalist reviewer must flag inline comments that make explicit factual claims
about CLI flag behaviour that are demonstrably wrong for well-known tools. The check
lives in a prompt spec, so this test pins the guidance against edits.

Issue #202 requires the finding map to the EXISTING `correctness-logic-error`
root-cause category with no new slug. Because the generalist does not emit categories
(meta-critic assigns them), we verify the mapping by (a) confirming the guidance
phrases the finding as a logic error, and (b) asserting no new category slug was
added to the controlled vocabulary.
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
    and cannot be satisfied by an unrelated occurrence elsewhere in the file.
    """
    parts = re.split(r"(?m)^### ", text)
    for part in parts:
        if part.lower().startswith(heading.lower()):
            return re.split(r"(?m)^(?:## |---\s*$)", part)[0]
    return ""


def test_generalist_has_cli_flag_comment_accuracy_scope_bullet() -> None:
    text = _read(GENERALIST)
    assert re.search(r"cli[ -]flag comment accuracy", text, re.IGNORECASE), (
        "reviewer-generalist.md must add a 'CLI flag comment accuracy' Scope bullet "
        "(issue #202)"
    )


def test_generalist_names_well_known_tools() -> None:
    text = _read(GENERALIST)
    for tool in ("zip", "tar", "curl", "uv", "aws"):
        assert tool in text, (
            f"reviewer-generalist.md must list '{tool}' as a well-known tool (issue "
            "#202)"
        )


def test_generalist_distinguishes_vague_from_explicit_claims() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "CLI Flag Comment Accuracy")
    assert section, (
        "### CLI Flag Comment Accuracy subsection not found in reviewer-generalist.md"
    )
    assert "vague" in section, (
        "reviewer-generalist.md must distinguish vague comments (no finding) from "
        "explicit incorrect claims (finding) in the CLI Flag Comment Accuracy "
        "subsection (issue #202)"
    )


def test_generalist_cli_flag_do_not_flag_list_present() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "CLI Flag Comment Accuracy")
    assert section, (
        "### CLI Flag Comment Accuracy subsection not found in reviewer-generalist.md"
    )
    assert "Do NOT flag" in section, (
        "the CLI flag comment accuracy guidance must include a 'Do NOT flag' list "
        "of false-positive guardrails in the subsection (issue #202)"
    )


def test_generalist_includes_zip_x_worked_example() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "CLI Flag Comment Accuracy")
    assert section, (
        "### CLI Flag Comment Accuracy subsection not found in reviewer-generalist.md"
    )
    assert "zip -X" in section, (
        "the CLI flag comment accuracy guidance must include the 'zip -X' worked "
        "example "
        "from issue #202"
    )


def test_generalist_explains_mtime_issue() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "CLI Flag Comment Accuracy")
    assert section, (
        "### CLI Flag Comment Accuracy subsection not found in reviewer-generalist.md"
    )
    assert "mtime" in section, (
        "the worked example must explain the mtime issue — the reason zip -X does not "
        "produce a stable/reproducible archive (issue #202)"
    )


def test_generalist_specifies_medium_severity() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "CLI Flag Comment Accuracy")
    assert section, (
        "### CLI Flag Comment Accuracy subsection not found in reviewer-generalist.md"
    )
    assert "`medium`" in section or "medium" in section.lower(), (
        "the CLI flag comment accuracy guidance must specify medium severity (issue "
        "#202)"
    )


def test_generalist_maps_to_correctness_logic_error() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "CLI Flag Comment Accuracy")
    assert section, (
        "### CLI Flag Comment Accuracy subsection not found in reviewer-generalist.md"
    )
    assert "correctness-logic-error" in section, (
        "the guidance must map findings to correctness-logic-error — no new slug "
        "needed "
        "(issue #202)"
    )


def test_generalist_states_diff_local_scope_guard() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "CLI Flag Comment Accuracy")
    assert section, (
        "### CLI Flag Comment Accuracy subsection not found in reviewer-generalist.md"
    )
    assert "diff-local" in section, (
        "the guidance must state that this check is diff-local only — do not grep "
        "the repo for existing flag comments (issue #202)"
    )


def test_no_new_category_slug_added_to_vocabulary() -> None:
    domains = _read(DOMAINS)
    assert "correctness-logic-error" in domains, (
        "correctness-logic-error must already exist in reviewer-domains.md"
    )
    for forbidden in (r"cli[_-]flag", r"incorrect[_-]comment", r"flag[_-]comment"):
        assert not re.search(r"\b" + forbidden + r"\b", domains), (
            f"issue #202 requires NO new slug; found '{forbidden}' variant in "
            "reviewer-domains.md"
        )


def test_meta_critic_unchanged_no_new_cli_flag_slug() -> None:
    meta = _read(META_CRITIC)
    for forbidden in (r"cli[_-]flag", r"incorrect[_-]comment", r"flag[_-]comment"):
        assert not re.search(r"\b" + forbidden + r"\b", meta), (
            f"issue #202 requires NO new slug; found '{forbidden}' variant in "
            "meta-critic.md"
        )
