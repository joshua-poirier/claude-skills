"""Pin the stable `{#slug}` on every generalist guidance heading (issue #525).

The slug list in references/guidance-sections.md must match the headings exactly,
so a new guidance subsection cannot be added without a slug.
"""

from __future__ import annotations

import importlib
import re
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "adversarial-review" / "scripts"))

load_guidance_slugs: Callable[[Path], list[str]] = importlib.import_module(
    "run_metrics"
).load_guidance_slugs

GENERALIST = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-generalist.md"
SLUG_LIST = REPO_ROOT / "adversarial-review" / "references" / "guidance-sections.md"

SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
H2 = re.compile(r"^## (?!#)")


def _guidance_headings() -> tuple[list[str], list[str]]:
    """Return (when-present `##` headings, Edge Case Guidance `###` headings)."""
    checks: list[str] = []
    edge: list[str] = []
    in_fence = False
    in_edge = False
    for line in GENERALIST.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if H2.match(line):
            in_edge = line.startswith("## Edge Case Guidance")
            if re.search(r"\(when present\)", line):
                checks.append(line)
        elif in_edge and line.startswith("### "):
            edge.append(line)
    return checks, edge


def _listed_slugs() -> list[str]:
    # Use the same parser the controller runs, so this test pins it too.
    return load_guidance_slugs(SLUG_LIST)


def test_load_guidance_slugs_fails_loudly(tmp_path: Path) -> None:
    for text in ("# no slugs heading\n- `a`\n", "# x\n\n## Slugs\n\nnone\n"):
        bad = tmp_path / "bad.md"
        bad.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            load_guidance_slugs(bad)


def test_heading_counts_and_slug_format() -> None:
    checks, edge = _guidance_headings()
    assert len(checks) == 10
    assert len(edge) == 18
    for heading in checks + edge:
        assert re.search(rf" \{{#{SLUG}\}}$", heading), f"missing slug: {heading}"


def test_slug_list_matches_headings_exactly() -> None:
    checks, edge = _guidance_headings()
    heading_slugs = [re.search(rf"\{{#({SLUG})\}}$", h).group(1) for h in checks + edge]  # type: ignore[union-attr]
    listed = _listed_slugs()
    assert len(listed) == 28
    assert len(set(listed)) == len(listed), "duplicate slugs in guidance-sections.md"
    assert len(set(heading_slugs)) == len(heading_slugs), "duplicate heading slugs"
    assert set(listed) == set(heading_slugs)
