"""Acceptance tests for #554: ticket-pickup resolves helper scripts via CLAUDE_PLUGIN_ROOT."""

from __future__ import annotations

import re
from pathlib import Path

SKILL = (
    Path(__file__).resolve().parent.parent
    / "ticket-pickup"
    / "skills"
    / "ticket-pickup"
    / "SKILL.md"
)
TEXT = SKILL.read_text(encoding="utf-8")


def test_no_base_dir_placeholder() -> None:
    # `grep -c '<base_dir>' SKILL.md` prints 0
    assert TEXT.count("<base_dir>") == 0


def test_no_path_placeholders() -> None:
    # `grep -cE '<[a-z_]+_path>' SKILL.md` prints 0
    assert re.findall(r"<[a-z_]+_path>", TEXT) == []


def test_no_read_tool_confirmation() -> None:
    # `grep -c 'Use the Read tool to confirm' SKILL.md` prints 0
    assert "Use the Read tool to confirm" not in TEXT


def test_script_invocations_use_plugin_root() -> None:
    # Every python3 invocation of a ticket-pickup script uses "${CLAUDE_PLUGIN_ROOT}/scripts/<name>.py"
    invocations = re.findall(r'python3\s+(\S+?\.py"?)\s', TEXT)
    assert invocations
    pattern = re.compile(r'"\$\{CLAUDE_PLUGIN_ROOT\}/scripts/[a-z_<>]+\.py"')
    bad = [i for i in invocations if not pattern.fullmatch(i)]
    assert bad == []
