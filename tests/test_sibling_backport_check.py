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
    assert branch_coverage_idx != -1, "Security-Critical Branch Test Coverage heading missing"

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
