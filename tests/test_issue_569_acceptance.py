"""Acceptance checks for ticket #569: ticket-pickup Phase 6 uses the helper scripts."""

from tests._ticket_pickup_text import runner_def, ticket_pickup_text

TEXT = ticket_pickup_text()
PERSISTENCE = (
    runner_def("_persisted") + runner_def("_commit_test") + runner_def("_persistence")
)
WEB_CHECK = runner_def("_web_check")

OUTCOME_TOKENS = (
    "skipped: no criteria marked Met",
    "already present",
    "not committed",
    "committed: <path>",
    "warning: failed (committed locally, push failed)",
    "warning: failed",
)


def test_skill_references_acceptance_test_guard_script():
    # criterion: grep -c 'acceptance_test_guard.py' >= 2 in SKILL.md
    for call in (
        "acceptance_test_guard.py",
        '[*guard, "baseline"',
        '[*guard, "finalize"',
    ):
        assert call in PERSISTENCE, call


def test_skill_references_web_check_script():
    # criterion: grep -c 'web_check.py' >= 2 in SKILL.md
    for call in ("web_check.py", '[*script, "gate"', '[*script, "record"'):
        assert call in WEB_CHECK, call


def test_skill_has_no_inline_needs_desktop_check_grep():
    # criterion: grep -c 'grep -Fxq needs-desktop-check' prints 0
    assert "grep -Fxq needs-desktop-check" not in TEXT


def test_skill_has_no_inline_frontend_web_path():
    # criterion: grep -c 'frontend/apps/web/src' prints 0
    assert "frontend/apps/web/src" not in TEXT


def test_outcome_token_table_unchanged():
    # criterion: outcome-token table (skipped: no criteria marked Met ... warning:
    # failed) unchanged
    for token in OUTCOME_TOKENS:
        if token != "committed: <path>":
            assert token in PERSISTENCE, token
    assert 'f"committed: {path}"' in PERSISTENCE
