import re
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "adversarial-review"
CONTROLLER = PLUGIN / "skills" / "review-loop-controller"
REFERENCES = PLUGIN / "references"
AGENTS = (
    "reviewer-generalist",
    "reviewer-security",
    "reviewer-architecture",
    "reviewer-iac",
    "reviewer-iac-ci",
    "meta-critic",
    "post-apply-generalist",
)


def _matching_lines(pattern: re.Pattern[str]) -> list[str]:
    hits: list[str] = []
    for root in (CONTROLLER, REFERENCES):
        assert root.is_dir(), root
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            text = path.read_text(encoding="utf-8", errors="ignore")
            hits += [
                f"{path.relative_to(PLUGIN)}: {line}"
                for line in text.splitlines()
                if pattern.search(line)
            ]
    return hits


def test_no_general_purpose_dispatch() -> None:
    """Criterion: `grep -rn 'general-purpose'
    adversarial-review/skills/review-loop-controller
    adversarial-review/references` prints nothing."""
    assert _matching_lines(re.compile("general-purpose")) == []


def test_no_frontmatter_stripping_instruction() -> None:
    """Criterion: `grep -rniE 'strip (the initial )?YAML frontmatter'
    adversarial-review/skills/review-loop-controller
    adversarial-review/references` prints nothing."""
    pattern = re.compile(r"strip (the initial )?YAML frontmatter", re.IGNORECASE)
    assert _matching_lines(pattern) == []


@pytest.mark.parametrize("agent", AGENTS)
def test_controller_names_registered_agent_type(agent: str) -> None:
    """Criterion: All seven `adversarial-review:<name>` strings from the table
    appear in the controller SKILL.md (or the reference files created by T28)."""
    paths = [CONTROLLER / "SKILL.md", *REFERENCES.glob("controller-phase-*.md")]
    text = "\n".join(p.read_text(encoding="utf-8") for p in paths)
    assert re.search(rf"adversarial-review:{re.escape(agent)}(?![\w-])", text)


@pytest.mark.parametrize("agent", AGENTS)
def test_agent_frontmatter_name_matches_type_suffix(agent: str) -> None:
    """Criterion: `uv run pytest tests/test_agent_dispatch_by_subagent_type.py`
    passes, including the frontmatter-name check for all seven agent files."""
    text = (PLUGIN / "agents" / f"{agent}.md").read_text(encoding="utf-8")
    assert text.startswith("---\n")
    frontmatter = text.split("\n---\n", 1)[0]
    assert re.findall(r"(?m)^name:[ \t]*(.+?)[ \t]*$", frontmatter) == [agent]
