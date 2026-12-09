"""Content guard for the reviewer-generalist invariant-enforcing test probing scope
(issue #283).

The generalist reviewer must adversarially probe the assertions/regexes inside a test
whose purpose is to enforce an invariant (especially a security invariant), rather than
trusting the test as an oracle. The check lives in a prompt spec, so this test pins the
guidance against edits.

Issue #283 requires the finding map to the EXISTING `correctness-logic-error` root-cause
category with no new slug (same choice issue #202 made). Because the generalist does
not emit categories itself (meta-critic assigns them), we verify the mapping by (a)
confirming the guidance phrases the finding as a false-pass / logic error, and (b)
asserting no new category slug was added to the controlled vocabulary.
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


def test_generalist_has_invariant_test_probing_scope_bullet() -> None:
    text = _read(GENERALIST)
    assert re.search(
        r"invariant-enforcing test assertion probing", text, re.IGNORECASE
    ), (
        "reviewer-generalist.md must add an "
        "'Invariant-enforcing test assertion probing' "
        "Scope bullet (issue #283)"
    )


def test_generalist_invariant_test_probing_subsection_present() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Invariant-Enforcing Test Assertion Probing")
    assert section, (
        "### Invariant-Enforcing Test Assertion Probing subsection not found in "
        "reviewer-generalist.md (issue #283)"
    )


def test_generalist_names_false_pass_hole_concept() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Invariant-Enforcing Test Assertion Probing")
    assert section, (
        "### Invariant-Enforcing Test Assertion Probing subsection not found"
    )
    assert "false-pass" in section.lower(), (
        "reviewer-generalist.md must name the 'false-pass' hole concept in the "
        "Invariant-Enforcing Test Assertion Probing subsection (issue #283)"
    )


def test_generalist_lists_greedy_quantifier_pattern() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Invariant-Enforcing Test Assertion Probing")
    assert section, (
        "### Invariant-Enforcing Test Assertion Probing subsection not found"
    )
    assert "greedy" in section.lower(), (
        "the guidance must call out greedy/unanchored quantifiers as a false-pass "
        "pattern (issue #283)"
    )


def test_generalist_includes_env_var_worked_example() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Invariant-Enforcing Test Assertion Probing")
    assert section, (
        "### Invariant-Enforcing Test Assertion Probing subsection not found"
    )
    assert "env_var" in section, (
        "the guidance must include the env_var() worked example from issue #283"
    )


def test_generalist_invariant_test_probing_do_not_flag_list_present() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Invariant-Enforcing Test Assertion Probing")
    assert section, (
        "### Invariant-Enforcing Test Assertion Probing subsection not found"
    )
    assert "Do NOT flag" in section, (
        "the invariant-enforcing test probing guidance must include a 'Do NOT flag' "
        "list of false-positive guardrails (issue #283)"
    )


def test_generalist_invariant_test_probing_maps_to_correctness_logic_error() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Invariant-Enforcing Test Assertion Probing")
    assert section, (
        "### Invariant-Enforcing Test Assertion Probing subsection not found"
    )
    assert "correctness-logic-error" in section, (
        "the guidance must map findings to correctness-logic-error — no new slug "
        "needed (issue #283)"
    )


def test_generalist_invariant_test_probing_states_diff_local_scope_guard() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, "Invariant-Enforcing Test Assertion Probing")
    assert section, (
        "### Invariant-Enforcing Test Assertion Probing subsection not found"
    )
    assert "diff-local" in section, (
        "the guidance must state this check is diff-local only — do not grep the "
        "repo for other invariant-enforcing tests (issue #283)"
    )


def test_no_new_category_slug_added_to_vocabulary() -> None:
    domains = _read(DOMAINS)
    assert "correctness-logic-error" in domains, (
        "correctness-logic-error must already exist in reviewer-domains.md"
    )
    for forbidden in (
        r"invariant[_-]enforc",
        r"false[_-]pass",
        r"test[_-]assertion[_-]prob",
    ):
        assert not re.search(r"\b" + forbidden, domains), (
            f"issue #283 requires NO new slug; found '{forbidden}' variant in "
            "reviewer-domains.md"
        )


def test_meta_critic_unchanged_no_new_invariant_test_slug() -> None:
    meta = _read(META_CRITIC)
    for forbidden in (
        r"invariant[_-]enforc",
        r"false[_-]pass",
        r"test[_-]assertion[_-]prob",
    ):
        assert not re.search(r"\b" + forbidden, meta), (
            f"issue #283 requires NO new slug; found '{forbidden}' variant in "
            "meta-critic.md"
        )
