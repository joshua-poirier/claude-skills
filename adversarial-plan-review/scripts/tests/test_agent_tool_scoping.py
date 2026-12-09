"""Regression test for claude-skills#408: read/JSON-only agents in
adversarial-plan-review must not carry Bash/Write/Edit access, or an
embedded imperative in plan.content (e.g. writing-plans' mandatory
"REQUIRED SUB-SKILL" header) can make one act on it instead of returning
JSON.
"""

import pathlib

import yaml

AGENTS_DIR = pathlib.Path(__file__).parent.parent.parent / "agents"

# Pure JSON-in/JSON-out agents: no file writes, no commands, ever.
READ_ONLY_AGENTS = [
    "estimator.md",
    "reviewer-triage.md",
    "reviewer-completeness.md",
    "reviewer-feasibility.md",
    "reviewer-alternatives.md",
    "reviewer-scope.md",
    "reviewer-risk.md",
    "meta-critic.md",
]

# plan-reviser is the sole agent whose documented contract is to apply
# accepted findings to the plan file directly (Read then Edit).
PLAN_REVISER_TOOLS = {"Read", "Edit"}


def _tools(path: pathlib.Path) -> set[str]:
    text = path.read_text()
    assert text.startswith("---\n"), f"{path} missing frontmatter"
    end = text.index("\n---\n", 4)
    frontmatter = yaml.safe_load(text[4:end])
    raw = frontmatter.get("tools", "")
    return {t.strip() for t in raw.split(",") if t.strip()}


def test_read_only_agents_have_no_write_or_bash_access() -> None:
    for name in READ_ONLY_AGENTS:
        tools = _tools(AGENTS_DIR / name)
        assert tools == {"Read"}, f"{name}: expected tools: Read, got {tools!r}"


def test_plan_reviser_is_scoped_to_read_and_edit_only() -> None:
    tools = _tools(AGENTS_DIR / "plan-reviser.md")
    assert tools == PLAN_REVISER_TOOLS, (
        f"plan-reviser.md: expected {PLAN_REVISER_TOOLS}, got {tools!r}"
    )
