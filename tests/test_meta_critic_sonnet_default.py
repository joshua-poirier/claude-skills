"""Content guard for the meta-critic model re-tier (issue #177 / SI-2, epic #174).

`meta_critic` is the single largest per-token cost in the adversarial-review
loop (runs ~2x/round: main round + Phase D). This test pins its default model
to `sonnet` in both places the default is documented:
  - review-loop-controller/SKILL.md : the built-in default the controller
    actually resolves via resolve_model() when no `.adversarial-review.yaml`
    override is present.
  - README.md                       : the illustrative example config block
    shown to users configuring `.adversarial-review.yaml` overrides.

A future edit reverting either location to `opus` (or letting the two drift)
regresses the SI-2 cost win silently; this test catches it in CI.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTROLLER_SKILL = (
    REPO_ROOT / "adversarial-review" / "skills" / "review-loop-controller" / "SKILL.md"
)
README = REPO_ROOT / "adversarial-review" / "README.md"


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def test_controller_built_in_default_is_sonnet() -> None:
    text = _read(CONTROLLER_SKILL)
    assert re.search(r"`meta_critic`[ \t]*=[ \t]*`sonnet`", text), (
        "review-loop-controller/SKILL.md must document the meta_critic "
        "built-in default as sonnet (issue #177)"
    )
    assert not re.search(r"`meta_critic`[ \t]*=[ \t]*`opus`", text), (
        "review-loop-controller/SKILL.md must not still document meta_critic's "
        "built-in default as opus (issue #177)"
    )


def test_readme_example_config_is_sonnet() -> None:
    text = _read(README)
    assert re.search(r"meta_critic:[ \t]*sonnet", text), (
        "README.md example config must show meta_critic: sonnet (issue #177)"
    )
    assert not re.search(r"meta_critic:[ \t]*opus", text), (
        "README.md example config must not still show meta_critic: opus (issue #177)"
    )
