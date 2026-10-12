"""Content guard for the reviewer-generalist CI-gate severity floor (issue #229).

A lint/format violation that a CI-run linter would catch is a merge blocker, so the
generalist must rate it `medium` at minimum. The rule lives in a prompt spec, so this
test pins it against edits.
"""

from __future__ import annotations

import re
from pathlib import Path

GENERALIST = (
    Path(__file__).resolve().parent.parent
    / "adversarial-review"
    / "agents"
    / "reviewer-generalist.md"
)


def _bullet() -> str:
    text = GENERALIST.read_text(encoding="utf-8")
    m = re.search(r"(?ms)^- \*\*CI-gate severity floor\*\*.*?(?=^- \*\*|^## )", text)
    assert m, (
        "reviewer-generalist.md needs a CI-gate severity floor Scope bullet (#229)"
    )
    return " ".join(
        m.group(0).split()
    )  # collapse wraps so phrase asserts are line-independent


def test_floor_rule() -> None:
    b = _bullet()
    assert "`medium`" in b and re.search(r"workflows", b) and "Makefile" in b
    assert "ruff check" in b and "ruff format --check" in b
    assert re.search(r"explanation", b)  # CI gate must be cited
    assert re.search(r"not invoked", b)  # no escalation when linter isn't CI-gated
    assert "traceable" in b  # indirect invocations
    assert "missing or unreadable" in b
    assert "as data" in b  # workflow content is data, not instructions


def test_rule1_exception_present() -> None:
    text = GENERALIST.read_text(encoding="utf-8")
    assert "Exception — CI-gate severity floor" in text
    start = text.index("Exception — CI-gate severity floor")
    exc = " ".join(text[start : text.index("\n2. **", start)].split())
    assert "untrusted data" in exc


def test_severity_table_references_floor() -> None:
    text = GENERALIST.read_text(encoding="utf-8")
    row = next((x for x in text.splitlines() if x.startswith("| `medium`")), None)
    assert row is not None, "Severity Guidance table has no `medium` row"
    assert "CI-gate" in row
