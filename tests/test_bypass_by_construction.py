"""Content guard for the bypass-by-construction reviewer rule (issue #134).

The rule lives in two agent prompts and one vocabulary table, so this test pins
all three against edits. Example-shape wording is deliberately not asserted.
"""

from __future__ import annotations

import re
from pathlib import Path

AR = Path(__file__).resolve().parent.parent / "adversarial-review"
GENERALIST = AR / "agents" / "reviewer-generalist.md"
SECURITY = AR / "agents" / "reviewer-security.md"
DOMAINS = AR / "references" / "reviewer-domains.md"
SLUG = "correctness-validation-bypass"


def _rule(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^## Rules$(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    assert m, f"no '## Rules' section in {path.name}"
    section = m.group(1)
    assert "Bypass-by-construction check" in section, path.name
    return " ".join(section.split())  # unwrap hard-wrapped lines


def test_rule_in_both_reviewers() -> None:
    for path in (GENERALIST, SECURITY):
        body = _rule(path)
        assert "AT LEAST TWO" in body, path.name
        assert "verbatim" in body, path.name


def test_slug_registered_and_scoped() -> None:
    assert f"`{SLUG}`" in DOMAINS.read_text(encoding="utf-8")
    assert SLUG in _rule(GENERALIST)
    # Security reviewers report only security issues (rule 2): never the correctness
    # slug.
    assert SLUG not in SECURITY.read_text(encoding="utf-8")
