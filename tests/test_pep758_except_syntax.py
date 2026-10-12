"""Content guard for the PEP 758 `except` false-positive guidance (issue #308).

Haiku-tier generalist and post-apply-generalist reviewers flagged parenthesis-free
`except A, B:` as a Python-2 SyntaxError on >=3.14 projects. The fix lives in prompt
specs, so this test pins it against edits.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
AGENTS = REPO_ROOT / "adversarial-review" / "agents"
GENERALIST = AGENTS / "reviewer-generalist.md"
POST_APPLY = AGENTS / "post-apply-generalist.md"
HEADING = "### Python-Version Syntax Claims (PEP 758)"


def _section() -> str:
    text = GENERALIST.read_text(encoding="utf-8")
    assert HEADING in text, f"missing subsection {HEADING!r}"
    return re.split(r"(?m)^### ", text.split(HEADING, 1)[1])[0]


def test_generalist_subsection_content() -> None:
    body = " ".join(_section().split())  # unwrap hard-wrapped lines
    for needle in (
        "PEP 758",
        "requires-python",
        "except A, B, C:",
        "except A, B as e:",
        ">=3.14",
    ):
        assert needle in body, needle


def test_generalist_subsection_placed_between_neighbours() -> None:
    text = GENERALIST.read_text(encoding="utf-8")
    narrow = text.index("### Narrow Exception Scope")
    ours = text.index(HEADING)
    bare = text.index("### Bare Callable Scan")
    assert narrow < ours < bare


def test_post_apply_rules_mention_pep758() -> None:
    text = POST_APPLY.read_text(encoding="utf-8")
    rules = text.split("## Rules", 1)[1].split("\n## ", 1)[0]
    assert "PEP 758" in rules
    assert "requires-python" in rules
