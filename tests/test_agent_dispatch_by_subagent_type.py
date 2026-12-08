"""Content guard: agents are dispatched by registered subagent_type (issue #580)."""

from __future__ import annotations

import json
import re
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "adversarial-review"
CONTROLLER_DIR = PLUGIN / "skills" / "review-loop-controller"
CONTROLLER = CONTROLLER_DIR / "SKILL.md"
FAILURE_MODES = PLUGIN / "references" / "failure-modes.md"
DOCS = [*CONTROLLER_DIR.rglob("*.md"), *(PLUGIN / "references").rglob("*.md")]
TABLE_ROW = re.compile(
    r"^\| `?([^|`\n]+?)`? \| `adversarial-review:([a-z-]+)` \|$", re.M
)
EXPECTED = {
    "generalist": "reviewer-generalist",
    "security": "reviewer-security",
    "architecture": "reviewer-architecture",
    "iac": "reviewer-iac",
    "iac_ci": "reviewer-iac-ci",
    "meta_critic": "meta-critic",
    "post-apply pass": "post-apply-generalist",
}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _all_docs() -> str:
    return "\n".join(_read(p) for p in DOCS)


def test_old_relay_mechanism_is_gone() -> None:
    text = _all_docs()
    assert "general-purpose" not in text
    assert not re.search(r"strip (the initial )?YAML frontmatter", text, re.I)
    assert "agent-file naming still departs" not in text


def test_table_matches_agent_frontmatter_names() -> None:
    agents = list((PLUGIN / "agents").glob("*.md"))
    names: set[str] = set()
    for agent in agents:
        match = re.match(r"---\nname: (\S+)\n", _read(agent))
        assert match, f"{agent.name}: no frontmatter name"
        assert match[1] == agent.stem
        names.add(match[1])
    rows = TABLE_ROW.findall(_read(CONTROLLER))
    assert len(rows) == len(agents) == 7
    assert dict(rows) == EXPECTED
    assert set(EXPECTED.values()) == names
    manifest = json.loads(_read(PLUGIN / ".claude-plugin" / "plugin.json"))
    assert manifest["name"] == "adversarial-review"


def test_dispatch_rules_are_stated() -> None:
    text = _read(CONTROLLER)
    assert "Do not Read agent prompt files in the main thread." in text
    assert (
        "Error: adversarial-review agents are not registered in this session — "
        "reinstall or reload the plugin." in text
    )


def test_repair_turn_follows_json_input_only() -> None:
    for path in (CONTROLLER, FAILURE_MODES):
        text = _read(path)
        assert re.search(
            r"append(s|ed)?( its prompt)? after the file-pointer prompt", text
        )
        assert "normal prompt" not in text
