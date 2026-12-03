"""Acceptance tests for #559: SKILL.md delegates to build_self_improvement.py."""

from __future__ import annotations

import pathlib

SKILL = (
    pathlib.Path(__file__).resolve().parent.parent
    / "ticket-pickup"
    / "skills"
    / "ticket-pickup"
    / "SKILL.md"
)


def _text():
    return SKILL.read_text(encoding="utf-8")


def test_no_tmp_si_paths():
    # "`grep -c '/tmp/si-' ticket-pickup/skills/ticket-pickup/SKILL.md` prints `0`"
    assert "/tmp/si-" not in _text()


def test_references_build_script():
    # "`grep -c 'build_self_improvement.py' ...SKILL.md` is at least `1`"
    assert "build_self_improvement.py" in _text()


def test_context_builder_section_at_most_25_lines():
    # "The `### Context builder` section is at most 25 lines"
    lines = _text().splitlines()
    start = next(
        i for i, ln in enumerate(lines) if ln.startswith("### Context builder")
    )
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("#")),
        len(lines),
    )
    assert end - start <= 25


def test_no_context_builder_purpose_dispatch():
    # "`grep -c 'purpose context-builder' ...SKILL.md` prints `0`"
    assert "purpose context-builder" not in _text()
