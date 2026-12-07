"""Acceptance tests for #561: sibling 2b prompt lives in a plugin agent."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT = ROOT / "ticket-pickup" / "agents" / "plan-review-improvement.md"
SKILL = ROOT / "ticket-pickup" / "skills" / "ticket-pickup" / "SKILL.md"


def _frontmatter() -> dict[str, str]:
    text = AGENT.read_text(encoding="utf-8")
    block = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    assert block, "agent file has no frontmatter"
    pairs = (ln.split(":", 1) for ln in block.group(1).splitlines() if ":" in ln)
    return {k.strip(): v.strip() for k, v in pairs}


def _sibling_2b_section() -> list[str]:
    lines = SKILL.read_text(encoding="utf-8").splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("### Sibling 2b"))
    end = next(
        (
            i
            for i in range(start + 1, len(lines))
            if lines[i].startswith("#") or lines[i] == "---"
        ),
        len(lines),
    )
    return lines[start:end]


def test_agent_file_exists_with_opus_model():
    """`plan-review-improvement.md` exists with `model: opus` in frontmatter."""
    assert AGENT.is_file()
    fm = _frontmatter()
    assert fm.get("name") == "plan-review-improvement"
    assert fm.get("description")
    assert fm.get("model") == "opus"


def test_sibling_2b_dispatches_plugin_agent():
    """`### Sibling 2b` contains `ticket-pickup:plan-review-improvement`."""
    section = "\n".join(_sibling_2b_section())
    assert section.count("ticket-pickup:plan-review-improvement") == 1
