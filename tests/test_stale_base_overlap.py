"""Content guard for the stale-base concurrent-overlap enrichment wiring (issue #256).

The stale-base overlap enrichment spans five prompt/doc files:
  - reviewer-generalist.md   : consumes stale_base_overlaps at review time
  - reviewer-domains.md      : defines the mergeability-stale-base-overlap category
  - context-builder/SKILL.md : documents building the stale_base_overlaps field
  - review-loop-controller/SKILL.md : documents forwarding stale_base_overlaps
  - meta-critic.md           : pins the mergeability-stale-base-overlap category

A future edit that drops stale_base_overlaps from the generalist prompt or
mergeability-stale-base-overlap from the controlled vocabulary would silently
break the enrichment pipeline. This test file pins those five sentinels so any
such regression is caught immediately in CI.

Mirrors the style of test_ruff_format_enrichment.py and test_lifecycle_protection.py.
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
    REPO_ROOT / "adversarial-review" / "skills" / "review-loop-controller" / "SKILL.md"
)
META_CRITIC = REPO_ROOT / "adversarial-review" / "agents" / "meta-critic.md"


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def test_generalist_documents_stale_base_overlaps() -> None:
    assert "stale_base_overlaps" in _read(GENERALIST), (
        "reviewer-generalist.md must document consuming the stale_base_overlaps "
        "enrichment field (issue #256)"
    )


def test_domains_defines_mergeability_stale_base_overlap() -> None:
    assert "mergeability-stale-base-overlap" in _read(DOMAINS), (
        "reviewer-domains.md must define the mergeability-stale-base-overlap "
        "category in the controlled vocabulary (issue #256)"
    )


def test_context_builder_skill_documents_stale_base_overlaps() -> None:
    assert "stale_base_overlaps" in _read(CONTEXT_BUILDER_SKILL), (
        "context-builder/SKILL.md must document constructing the "
        "stale_base_overlaps enrichment field (issue #256)"
    )


def test_controller_skill_documents_stale_base_overlaps() -> None:
    assert "stale_base_overlaps" in _read(CONTROLLER_SKILL), (
        "review-loop-controller/SKILL.md must document forwarding "
        "stale_base_overlaps to reviewers (issue #256)"
    )


def test_meta_critic_pins_mergeability_stale_base_overlap() -> None:
    assert "mergeability-stale-base-overlap" in _read(META_CRITIC), (
        "meta-critic.md must pin the mergeability-stale-base-overlap category "
        "in the controlled vocabulary (issue #256)"
    )
