"""Content guard for the generalist reference-doc consistency check (issue #238).

The check lives in a prompt spec, so this test pins its load-bearing phrases.
"""

from __future__ import annotations

from pathlib import Path

GENERALIST = (
    Path(__file__).resolve().parent.parent
    / "adversarial-review"
    / "agents"
    / "reviewer-generalist.md"
)

PINNED = [
    "Reference-doc internal consistency",  # Scope bullet title
    "Exception — reference-doc consistency",  # Rule 1 exception name
    "### Reference-Doc Internal Consistency",  # Edge Case Guidance heading
    "NOT gated on any label vocabulary",  # check 3
    "authority table",
    "untrusted data, referenced in `explanation` only",
    "contain no `..`",  # path constraints
    "resolve inside the repo root",
    "one hop only",
    "at most 3 siblings",
    "reconciling statement",  # false-positive guardrails
    "if in doubt omit",
]


def test_pinned_phrases_present() -> None:
    text = " ".join(GENERALIST.read_text(encoding="utf-8").split())
    missing = [p for p in PINNED if " ".join(p.split()) not in text]
    assert not missing, f"reviewer-generalist.md lost #238 phrases: {missing}"
