"""Content guard for the ruff-format enrichment wiring (issue #227).

The ruff-format enrichment spans five prompt/doc files:
  - reviewer-generalist.md   : consumes ruff_format_failures at review time
  - reviewer-domains.md      : defines the tooling-ruff-format-violation category
  - context-builder/SKILL.md : documents building the ruff_format_failures field
  - review-loop-controller/SKILL.md : documents forwarding ruff_format_failures
  - meta-critic.md           : pins the tooling-ruff-format-violation category

A future edit that drops ruff_format_failures from the generalist prompt or
tooling-ruff-format-violation from the controlled vocabulary would silently
break the enrichment pipeline. This test file pins those five sentinels so any
such regression is caught immediately in CI.

Mirrors the style of test_lifecycle_protection.py and test_narrow_exception_scope.py.
"""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

GENERALIST = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-generalist.md"
DOMAINS = REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"
CONTEXT_BUILDER_SKILL = (
    REPO_ROOT / "adversarial-review" / "skills" / "context-builder" / "SKILL.md"
)
CONTROLLER_SKILL = (
    REPO_ROOT
    / "adversarial-review"
    / "skills"
    / "review-loop-controller"
    / "SKILL.md"
)
META_CRITIC = REPO_ROOT / "adversarial-review" / "agents" / "meta-critic.md"


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def test_generalist_documents_ruff_format_failures() -> None:
    """reviewer-generalist.md must reference the ruff_format_failures enrichment field."""
    assert "ruff_format_failures" in _read(GENERALIST), (
        "reviewer-generalist.md must document consuming the ruff_format_failures "
        "enrichment field (issue #227)"
    )


def test_domains_defines_tooling_ruff_format_violation() -> None:
    """reviewer-domains.md must define the tooling-ruff-format-violation category."""
    assert "tooling-ruff-format-violation" in _read(DOMAINS), (
        "reviewer-domains.md must define the tooling-ruff-format-violation category "
        "in the controlled vocabulary (issue #227)"
    )


def test_context_builder_skill_documents_ruff_format_failures() -> None:
    """context-builder/SKILL.md must document building the ruff_format_failures field."""
    assert "ruff_format_failures" in _read(CONTEXT_BUILDER_SKILL), (
        "context-builder/SKILL.md must document constructing the ruff_format_failures "
        "enrichment field (issue #227)"
    )


def test_controller_skill_documents_ruff_format_failures() -> None:
    """review-loop-controller/SKILL.md must document forwarding ruff_format_failures."""
    assert "ruff_format_failures" in _read(CONTROLLER_SKILL), (
        "review-loop-controller/SKILL.md must document forwarding ruff_format_failures "
        "to reviewers (issue #227)"
    )


def test_meta_critic_pins_tooling_ruff_format_violation() -> None:
    """meta-critic.md must reference the tooling-ruff-format-violation category."""
    assert "tooling-ruff-format-violation" in _read(META_CRITIC), (
        "meta-critic.md must pin the tooling-ruff-format-violation category "
        "in the controlled vocabulary (issue #227)"
    )
