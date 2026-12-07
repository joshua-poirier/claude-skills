"""Acceptance tests for #560: sibling 2a prompt lives in a plugin agent."""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
AGENT = ROOT / "ticket-pickup" / "agents" / "review-improvement.md"
SKILL = ROOT / "ticket-pickup" / "skills" / "ticket-pickup" / "SKILL.md"


def _frontmatter():
    text = AGENT.read_text(encoding="utf-8")
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert match, "agent file has no frontmatter"
    return dict(
        line.split(":", 1) for line in match.group(1).splitlines() if ":" in line
    )


def test_agent_declares_opus_model():
    # "`ticket-pickup/agents/review-improvement.md` exists with `model: opus`
    # in its frontmatter."
    fm = _frontmatter()
    assert fm["model"].strip() == "opus"
    assert fm["name"].strip() == "review-improvement"


def test_sibling_2a_section_is_short_and_dispatches_agent():
    # "The `### Sibling 2a` section of SKILL.md is at most 20 lines and contains
    # `ticket-pickup:review-improvement`."
    lines = SKILL.read_text(encoding="utf-8").splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("### Sibling 2a"))
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("#")),
        len(lines),
    )
    section = lines[start:end]
    while section and not section[-1].strip():
        section.pop()
    assert len(section) <= 20
    assert "ticket-pickup:review-improvement" in "\n".join(section)
