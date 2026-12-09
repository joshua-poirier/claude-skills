"""Content guard for the reviewer-generalist narrow-exception-scope check (issue #71).

The generalist reviewer must flag a `try` block whose specific `except` clause is
narrower than the exception surface of the operations inside it — the canonical case
being `except OSError` wrapping ORM/database calls that raise `sqlalchemy.exc.*`,
which are not OSError subclasses and so escape the handler. The check lives in a
prompt spec, so this test pins the guidance against edits.

Issue #71 requires the finding map to the EXISTING `correctness-error-handling`
root-cause category with NO new slug. Because the generalist does not emit categories
(meta-critic assigns them), we verify the mapping by (a) confirming the guidance
phrases the finding as error handling and (b) asserting no new slug was added to the
controlled vocabulary or pinned in meta-critic.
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

    Splits on '### ' boundaries so assertions target only the relevant subsection,
    bounded at the next '## '-level heading or '---' separator.
    """
    parts = re.split(r"(?m)^### ", text)
    for part in parts:
        if part.lower().startswith(heading.lower()):
            return re.split(r"(?m)^(?:## |---\s*$)", part)[0]
    return ""


def test_generalist_has_narrow_exception_scope_scope_bullet() -> None:
    # AC #1: guidance on narrow exception scope is present.
    text = _read(GENERALIST)
    assert re.search(r"narrow exception scope", text, re.IGNORECASE), (
        "reviewer-generalist.md must add a 'Narrow exception scope' Scope bullet "
        "(issue #71)"
    )


def test_generalist_names_os_catch_plus_non_os_operations() -> None:
    # AC #2: the specific high-risk combination — OS-level catch + non-OS operations.
    section = _extract_subsection(_read(GENERALIST), "Narrow Exception Scope")
    assert section, "### Narrow Exception Scope subsection not found"
    assert "OSError" in section, "guidance must name the OS-level catch (OSError)"
    # The escaping non-OS surface — SQLAlchemy is the canonical example.
    assert "sqlalchemy" in section.lower(), (
        "guidance must identify a non-OS operation surface that escapes the catch "
        "(issue #71 AC #2)"
    )


def test_generalist_includes_oserror_plus_orm_example() -> None:
    # AC #4: a worked example with `except OSError` + an ORM/DB call. Anchored on the
    # store factory call from the substra#466 case, unique to the worked example.
    # NOTE: The function-name assertions below are intentionally brittle pins on the
    # specific worked example used in issue #71. If the worked example is replaced with
    # a different valid ORM case, update these pins to match the new function names.
    # Do not interpret a failure here as a correctness regression without first checking
    # whether the worked example itself changed.
    section = _extract_subsection(_read(GENERALIST), "Narrow Exception Scope")
    assert section, "### Narrow Exception Scope subsection not found"
    assert "except OSError" in section, "example must show the `except OSError` clause"
    assert "make_metadata_store" in section or "get_active_checkout" in section, (
        "example must show an ORM/database call inside the try block (issue #71 AC #4)"
    )


def test_generalist_specifies_medium_severity() -> None:
    section = _extract_subsection(_read(GENERALIST), "Narrow Exception Scope")
    assert section, "### Narrow Exception Scope subsection not found"
    assert "`medium`" in section or "medium severity" in section.lower(), (
        "the narrow-exception-scope guidance must specify medium severity (issue #71)"
    )


def test_generalist_maps_to_existing_error_handling_category() -> None:
    # AC #3: reuse the existing category, signalled by framing the finding as error
    # handling (the generalist emits no category itself).
    section = _extract_subsection(_read(GENERALIST), "Narrow Exception Scope")
    assert section, "### Narrow Exception Scope subsection not found"
    assert "correctness-error-handling" in section, (
        "guidance must name the existing correctness-error-handling category "
        "(issue #71 AC #3)"
    )


def test_generalist_disambiguates_from_overly_broad_check() -> None:
    # The new narrow check is the inverse of the existing 'Overly-broad exception
    # catches' bullet; the guidance must distinguish them so reviewers don't conflate.
    section = _extract_subsection(_read(GENERALIST), "Narrow Exception Scope")
    assert section, "### Narrow Exception Scope subsection not found"
    assert re.search(r"overly[- ]broad|inverse|too broad", section, re.IGNORECASE), (
        "guidance must distinguish the narrow-scope check from the overly-broad "
        "catch check (issue #71)"
    )


def test_generalist_states_false_positive_guardrail() -> None:
    # Anti-false-positive: do not flag a catch-all, and require a nameable escaping
    # type rather than speculative 'something could escape'.
    section = _extract_subsection(_read(GENERALIST), "Narrow Exception Scope")
    assert section, "### Narrow Exception Scope subsection not found"
    assert re.search(r"do not flag", section, re.IGNORECASE), (
        "guidance must include explicit do-not-flag guardrails to bound false "
        "positives (issue #71)"
    )
    assert re.search(r"except Exception|catch-all|catch all", section), (
        "guardrails must exclude catch-all handlers from this check (issue #71)"
    )


def test_no_new_category_slug_added_to_vocabulary() -> None:
    # AC #3: no new slug. The existing error-handling category must remain and no
    # exception-scope-specific slug may be introduced.
    # NOTE: This is a precedent-inherited belt-and-suspenders guard (from
    # test_config_value_guard.py) rather than a standalone AC. The plan's
    # architecture already commits to no new slug; this test enforces that commitment
    # as a CI guardrail against future accidental additions.
    domains = _read(DOMAINS)
    assert "correctness-error-handling" in domains
    for forbidden in (
        r"narrow[_-]exception",
        r"exception[_-]scope",
        r"narrow[_-]catch",
    ):
        assert not re.search(r"\b" + forbidden + r"\b", domains), (
            f"issue #71 requires NO new slug; found '{forbidden}' variant in "
            "reviewer-domains.md"
        )


def test_meta_critic_unchanged_no_new_exception_scope_slug() -> None:
    # NOTE: Precedent-inherited guard (mirrors test_config_value_guard.py). Confirms
    # meta-critic.md was not modified to pin a new slug — the plan explicitly leaves
    # meta-critic.md and reviewer-domains.md untouched.
    meta = _read(META_CRITIC)
    for forbidden in (
        r"narrow[_-]exception",
        r"exception[_-]scope",
        r"narrow[_-]catch",
    ):
        assert not re.search(r"\b" + forbidden + r"\b", meta), (
            f"issue #71 requires NO new slug; found '{forbidden}' variant in "
            "meta-critic.md"
        )
