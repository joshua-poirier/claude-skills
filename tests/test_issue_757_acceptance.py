"""Acceptance tests for issue #757: last activity shown while a step runs."""

from __future__ import annotations

import json
import pathlib
import sys
from typing import Any

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "ticket-pickup" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import headless  # noqa: E402


def _assistant(text: str) -> str:
    block: dict[str, Any] = {"type": "text", "text": text}
    event = {"type": "assistant", "message": {"content": [block]}}
    return json.dumps(event) + "\n"


def test_last_activity_is_redacted_and_truncated(tmp_path: pathlib.Path) -> None:
    """Last-activity text goes through `redact_secrets` and is truncated."""
    secret = "ghp_" + "a" * 36
    text = f"token {secret} " + "y" * (headless.ACTIVITY_LIMIT * 2)
    log = tmp_path / "step.log"
    log.write_text(_assistant(text))
    out = headless.last_activity(log)
    assert out is not None
    assert secret not in out
    assert len(out) <= headless.ACTIVITY_LIMIT


def test_last_activity_tolerates_missing_or_partial_log(
    tmp_path: pathlib.Path,
) -> None:
    """A missing or half-written step log does not make `status` fail."""
    assert headless.last_activity(tmp_path / "absent.log") is None
    partial = tmp_path / "partial.log"
    partial.write_text(_assistant("working") + '{"type": "assist')
    assert headless.last_activity(partial) == "working"
    partial.write_text('{"type": "assist')
    assert headless.last_activity(partial) is None
