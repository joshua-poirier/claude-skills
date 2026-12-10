"""Acceptance tests for #559: Phase 6 delegates to build_self_improvement.py."""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

from tests._ticket_pickup_text import ticket_pickup_text

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "ticket-pickup" / "scripts") not in sys.path:
    sys.path.append(str(REPO_ROOT / "ticket-pickup" / "scripts"))
import pickup_runner  # noqa: E402

RUNNER = Path(pickup_runner.__file__).read_text(encoding="utf-8")


def _text():
    return ticket_pickup_text()


def test_no_tmp_si_paths():
    # "`grep -c '/tmp/si-' ticket-pickup/skills/ticket-pickup/SKILL.md` prints `0`"
    assert "/tmp/si-" not in _text()


def test_references_build_script():
    assert "build_self_improvement.py" in RUNNER


def test_context_builder_function_at_most_40_lines():
    source = inspect.getsource(pickup_runner._context_builder)
    assert len(source.splitlines()) <= 40


def test_no_context_builder_purpose_dispatch():
    # "`grep -c 'purpose context-builder' ...SKILL.md` prints `0`"
    assert "purpose context-builder" not in _text()
