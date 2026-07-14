"""Content guard for the reviewer-security Sibling Backport Check (issue #279).

The security reviewer must check, after a hardening fix to an injection/
interpolation vulnerability, whether the same unfixed construct still exists
elsewhere in a file already present in diff.files. The check lives in a
prompt spec, so this test pins the heading's presence and position against
future edits.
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


def test_sibling_backport_check_heading_present() -> None:
    text = _read(SECURITY)
    assert "## Sibling Backport Check\n" in text, (
        "reviewer-security.md must contain exactly '## Sibling Backport Check' "
        "as a top-level (##) section heading (issue #279)"
    )


def test_sibling_backport_check_positioned_between_neighbors() -> None:
    text = _read(SECURITY)
    same_file_idx = text.find("## Same-File Exhaustion Rule\n")
    sibling_idx = text.find("## Sibling Backport Check\n")
    branch_coverage_idx = text.find("## Security-Critical Branch Test Coverage\n")

    assert same_file_idx != -1, "Same-File Exhaustion Rule heading missing"
    assert sibling_idx != -1, "Sibling Backport Check heading missing"
    assert branch_coverage_idx != -1, (
        "Security-Critical Branch Test Coverage heading missing"
    )

    assert same_file_idx < sibling_idx < branch_coverage_idx, (
        "Sibling Backport Check must be positioned between Same-File Exhaustion "
        "Rule and Security-Critical Branch Test Coverage (issue #279)"
    )


def test_new_slug_present_exactly_once_in_domains() -> None:
    text = _read(DOMAINS)
    count = len(re.findall(r"security-unfixed-sibling-pattern", text))
    assert count == 1, (
        f"security-unfixed-sibling-pattern must appear exactly once in "
        f"reviewer-domains.md, found {count} (issue #279)"
    )


def _normalize_whitespace(text: str) -> str:
    """Collapse runs of whitespace (incl. line-wrap newlines) to a single space,
    so pinned-sentence checks survive cosmetic prose reflow but still fail if the
    sentence itself is altered or removed."""
    return re.sub(r"\s+", " ", text)


def test_sibling_check_scopes_grep_to_diff_files_only() -> None:
    """Rule-3 carve-out boundary: the check must not authorize a repo-wide grep.

    If this sentence is silently loosened, the check could be read as permitting
    an unbounded repository search instead of the files the diff already touches.
    """
    text = _normalize_whitespace(_read(SECURITY))
    assert (
        "Do not grep the wider repository for this check — scope is limited to "
        "files the diff already touches."
    ) in text, (
        "Sibling Backport Check must scope its Grep/Read carve-out to files "
        "already in diff.files, not the wider repository (issue #279)"
    )


def test_sibling_check_location_anchored_to_diff_visible_fix() -> None:
    """Rule-3 / output-schema compliance: location must never point at the
    unfixed sibling's out-of-diff line, or findings would fail the controller's
    hunk-range check.
    """
    text = _normalize_whitespace(_read(SECURITY))
    assert "`location` MUST still point at the diff-visible hardened fix" in text, (
        "Sibling Backport Check must require location to anchor to the "
        "diff-visible hardened fix, never the unfixed sibling (issue #279)"
    )
    assert "never at the unfixed sibling's line" in text, (
        "Sibling Backport Check must explicitly forbid anchoring location at "
        "the unfixed sibling's line (issue #279)"
    )


def test_meta_critic_pins_new_slug_and_prefers_over_injection_slugs() -> None:
    """The reviewer names `security-unfixed-sibling-pattern`, so the meta-critic
    must pin it (like the other reviewer-security-originated slugs) to keep
    canonical_key stable across rounds. Without a pinning rule the meta-critic
    could re-bucket the finding to a generic injection-* slug, breaking
    cross-round dedup (issue #279).
    """
    text = _read(META_CRITIC)
    assert "security-unfixed-sibling-pattern" in text, (
        "meta-critic must pin the security-unfixed-sibling-pattern category "
        "for a stable canonical_key across rounds (issue #279)"
    )
    assert "Prefer this slug over the more generic `injection-sql`" in text, (
        "meta-critic pinning rule must direct preference for the "
        "security-unfixed-sibling-pattern slug over the generic injection-* "
        "slugs it could otherwise be miscategorized as (issue #279)"
    )
