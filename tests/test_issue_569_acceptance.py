"""Acceptance checks for ticket #569: ticket-pickup Phase 6 uses the helper scripts."""

import inspect
import sys
from pathlib import Path

from tests._ticket_pickup_text import ticket_pickup_text

TEXT = ticket_pickup_text()

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "ticket-pickup" / "scripts") not in sys.path:
    sys.path.append(str(REPO_ROOT / "ticket-pickup" / "scripts"))
import pickup_runner  # noqa: E402

RUNNER = Path(pickup_runner.__file__).read_text(encoding="utf-8")

OUTCOME_TOKENS = (
    "skipped: no criteria marked Met",
    "already present",
    "not committed",
    "committed: <path>",
    "warning: failed (committed locally, push failed)",
    "warning: failed",
)


def test_skill_references_acceptance_test_guard_script():
    source = inspect.getsource(pickup_runner._persistence)
    assert '"acceptance_test_guard.py"' in source
    assert '[*guard, "baseline",' in source
    assert '[*guard, "finalize",' in source


def test_skill_references_web_check_script():
    source = inspect.getsource(pickup_runner._web_check)
    assert '"web_check.py"' in source
    assert '[*script, "gate",' in source
    assert '[*script, "record",' in source


def test_skill_has_no_inline_needs_desktop_check_grep():
    # criterion: grep -c 'grep -Fxq needs-desktop-check' prints 0
    assert "grep -Fxq needs-desktop-check" not in TEXT


def test_skill_has_no_inline_frontend_web_path():
    # criterion: grep -c 'frontend/apps/web/src' prints 0
    assert "frontend/apps/web/src" not in TEXT


def test_outcome_token_table_unchanged():
    for token in OUTCOME_TOKENS:
        assert token.replace("<path>", "{path}") in RUNNER, token
