"""Content guard for the reviewer-generalist Windows CRLF double-translation scope
(issue #340).

The generalist reviewer must flag text-mode file writes of content that already
contains `\\r\\n` line endings (e.g. Python's `csv` module) written without
`newline=""`. On Windows, text-mode write translates every `\\n` to `\\r\\n`, so an
existing `\\r\\n` becomes `\\r\\r\\n`, corrupting the output. The check lives in a
prompt spec, so this test pins the guidance against edits.

Issue #340 requires the finding map to the EXISTING `correctness-logic-error`
root-cause category with no new slug. Because the generalist does not emit
categories (meta-critic assigns them), we verify the mapping by (a) confirming the
guidance phrases the finding appropriately, and (b) asserting no new category slug
was added to the controlled vocabulary.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GENERALIST = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-generalist.md"
DOMAINS = REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"
META_CRITIC = REPO_ROOT / "adversarial-review" / "agents" / "meta-critic.md"

HEADING = "Windows CRLF Double-Translation on Text-Mode Writes"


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


def test_generalist_has_crlf_scope_bullet() -> None:
    text = _read(GENERALIST)
    # Anchored on the bullet markup: a bare phrase match would also be satisfied by
    # the '### ' subsection heading and the scope bullet's own cross-reference,
    # leaving the load-bearing Scope-list entry unpinned.
    bullet = re.search(
        r"(?m)^- \*\*Windows CRLF double-translation on text-mode writes\*\*",
        text,
        re.IGNORECASE,
    )
    assert bullet, (
        "reviewer-generalist.md must add a 'Windows CRLF double-translation on "
        "text-mode writes' Scope bullet (issue #340)"
    )
    # ...and it must sit inside the 'Report the following categories of finding'
    # list, i.e. before the '**Do NOT report:**' terminator.
    assert bullet.start() < text.index("**Do NOT report:**"), (
        "the CRLF Scope bullet must live in the 'Report the following categories "
        "of finding' list (issue #340)"
    )


def test_generalist_crlf_subsection_present() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, HEADING)
    assert section, f"### {HEADING} subsection not found in reviewer-generalist.md"


def test_generalist_crlf_names_newline_kwarg() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, HEADING)
    assert section, f"### {HEADING} subsection not found in reviewer-generalist.md"
    assert 'newline=""' in section, (
        'the CRLF guidance must name the newline="" fix (issue #340)'
    )


def test_generalist_crlf_explains_double_translation() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, HEADING)
    assert section, f"### {HEADING} subsection not found in reviewer-generalist.md"
    assert r"\r\r\n" in section, (
        "the guidance must explain the \\r\\n -> \\r\\r\\n double-translation "
        "mechanism (issue #340)"
    )


def test_generalist_crlf_names_csv_module_source() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, HEADING)
    assert section, f"### {HEADING} subsection not found in reviewer-generalist.md"
    assert "csv" in section.lower(), (
        "the guidance must name the csv module as a canonical CRLF-emitting "
        "source (issue #340)"
    )


def test_generalist_crlf_covers_direct_filehandle_csv_writer() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, HEADING)
    assert section, f"### {HEADING} subsection not found in reviewer-generalist.md"
    assert "writerow" in section, (
        "the guidance must cover csv.writer/DictWriter writing directly to a "
        "text-mode filehandle (no intermediate .write(s) call) — the most common "
        "real-world instance of this bug (issue #340)"
    )


def test_generalist_crlf_requires_diff_determinable_platform_target() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, HEADING)
    assert section, f"### {HEADING} subsection not found in reviewer-generalist.md"
    assert "CI configuration" in section, (
        "the guidance must require the Windows target to be determinable from "
        "the diff, not assumed because CI runs POSIX (issue #340)"
    )
    # Markup-insensitive: emphasis around "any" is cosmetic, the clause is not.
    assert re.search(r"may live in \W*any\W* file in `diff\.files`", section), (
        "the guidance must state the Windows declaration may live in any file in "
        "diff.files, not just the file containing the write (issue #340)"
    )


def test_generalist_crlf_do_not_flag_list_present() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, HEADING)
    assert section, f"### {HEADING} subsection not found in reviewer-generalist.md"
    assert "Do NOT flag" in section, (
        "the CRLF guidance must include a 'Do NOT flag' list of false-positive "
        "guardrails (issue #340)"
    )
    # The header alone is not the guardrail — pin each bullet's substance. Scoped to
    # the list itself: several needles also appear in the trigger conditions, so a
    # whole-section search would let individual bullets be deleted silently.
    block = section.split("**Do NOT flag:**", 1)[1].split("**Severity:**")[0]
    guardrails = {
        'newline="\\n"': 'newline="\\n" is equally exempt (it disables translation)',
        "write_bytes": "binary-mode writes are excluded",
        "no plausible CRLF-emitting source": "LF-only content is excluded",
        'dialect="unix"': "csv writers emitting bare \\n are excluded",
        "write-side only": "read-side text mode is out of scope for this check",
        "cross-platform": "code with no diff-established Windows target is excluded",
    }
    for needle, why in guardrails.items():
        assert needle in block, (
            f"the CRLF 'Do NOT flag' list must state that {why} (issue #340)"
        )


def test_generalist_crlf_condition2_qualifies_csv_dialect_default() -> None:
    """csv writers emit \\r\\n only by default — `dialect="unix"` emits bare \\n.

    An earlier revision said "always ... by construction", which told the reviewer
    to assert the CRLF precondition without inspecting the writer's arguments.
    """
    text = _read(GENERALIST)
    section = _extract_subsection(text, HEADING)
    assert section, f"### {HEADING} subsection not found in reviewer-generalist.md"
    cond2 = section.split("2. The content plausibly", 1)[-1].split("\n3. ")[0]
    assert "the `excel` dialect" in cond2 and "lineterminator=" in cond2, (
        "condition 2 must qualify csv \\r\\n emission as the excel-dialect default "
        "and tell the reviewer to check the writer's arguments (issue #340)"
    )
    assert "always" not in cond2, (
        "condition 2 must not claim csv writers *always* emit \\r\\n (issue #340)"
    )


def test_generalist_crlf_covers_append_and_path_open() -> None:
    """Append and `Path.open` translate newlines exactly as `open(path, "w")` does."""
    text = _read(GENERALIST)
    section = _extract_subsection(text, HEADING)
    assert section, f"### {HEADING} subsection not found in reviewer-generalist.md"
    for needle in ('`"a"`', '`"at"`', "path.open("):
        assert needle in section, (
            f"trigger 1 must cover {needle} — enumerating only w/wt reads as "
            "exhaustive and silently drops append (issue #340)"
        )


def test_generalist_crlf_worked_example_present() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, HEADING)
    assert section, f"### {HEADING} subsection not found in reviewer-generalist.md"
    # Needle unique to the code block: `write_text(csv_seed` also appears in the
    # `suggestion` bullet, so it would not detect deletion of the example itself.
    assert "build_csv_seed(variant)" in section, (
        "the CRLF guidance must keep the worked example from the live miss "
        "(issue #340 / oasis-montaj-skills#99)"
    )


def test_generalist_crlf_suggestion_flags_write_text_version_floor() -> None:
    """`Path.write_text` gained `newline=` in 3.10; suggesting it on 3.9 raises."""
    text = _read(GENERALIST)
    section = _extract_subsection(text, HEADING)
    assert section, f"### {HEADING} subsection not found in reviewer-generalist.md"
    assert "3.10" in section and "TypeError" in section, (
        "the suggestion must warn that Path.write_text(newline=) requires Python "
        "3.10+ and raises TypeError on older targets (issue #340)"
    )
    assert 'open(path, "w", encoding="utf-8", newline="")' in section, (
        "the suggestion must give the open(..., newline='') fallback for targets "
        "older than 3.10 (issue #340)"
    )


def test_generalist_crlf_specifies_medium_severity() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, HEADING)
    assert section, f"### {HEADING} subsection not found in reviewer-generalist.md"
    # Anchored on the Severity paragraph — a bare "`medium`" is also satisfied by
    # the worked example's severity bullet, leaving the escalation rule unpinned.
    assert "**Severity:** `medium`" in section, (
        "the CRLF guidance must specify medium severity (issue #340)"
    )
    assert "`high`" in section, (
        "the CRLF guidance must keep the high-severity escalation rule (issue #340)"
    )


def test_generalist_crlf_maps_to_correctness_logic_error() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, HEADING)
    assert section, f"### {HEADING} subsection not found in reviewer-generalist.md"
    assert "correctness-logic-error" in section, (
        "the guidance must map findings to correctness-logic-error — no new "
        "slug needed (issue #340)"
    )


def test_no_new_category_slug_added_to_vocabulary() -> None:
    domains = _read(DOMAINS)
    assert "correctness-logic-error" in domains, (
        "correctness-logic-error must already exist in reviewer-domains.md"
    )
    # Substring (not \b-anchored) match: \b would let snake_case slugs such as
    # `crlf_double_translation` slip past every pattern.
    for forbidden in ("crlf", r"newline[_-]translation", r"double[_-]translation"):
        assert not re.search(forbidden, domains, re.IGNORECASE), (
            f"issue #340 requires NO new slug; found '{forbidden}' variant in "
            "reviewer-domains.md"
        )


def test_meta_critic_unchanged_no_new_crlf_slug() -> None:
    meta = _read(META_CRITIC)
    # Substring (not \b-anchored) match: \b would let snake_case slugs such as
    # `crlf_double_translation` slip past every pattern.
    for forbidden in ("crlf", r"newline[_-]translation", r"double[_-]translation"):
        assert not re.search(forbidden, meta, re.IGNORECASE), (
            f"issue #340 requires NO new slug; found '{forbidden}' variant in "
            "meta-critic.md"
        )
