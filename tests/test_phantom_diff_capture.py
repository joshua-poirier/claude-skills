"""Content guard for the phantom-diff-capture gate (issue #214).

The fix spans a deterministic helper (verify_diff_capture.py), a context-builder
verification step (Step 4a), and a failure mode (FM-17). These checks pin the
wiring so a later edit cannot silently drop the gate and re-open the bug.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CB = REPO_ROOT / "adversarial-review" / "skills" / "context-builder" / "SKILL.md"
FM = REPO_ROOT / "adversarial-review" / "references" / "failure-modes.md"
SCRIPT = REPO_ROOT / "adversarial-review" / "scripts" / "verify_diff_capture.py"
BUILD_CONTEXT = REPO_ROOT / "adversarial-review" / "scripts" / "build_context.py"
README = REPO_ROOT / "adversarial-review" / "scripts" / "README.md"


def _read(p: Path) -> str:
    assert p.is_file(), f"expected file missing: {p}"
    return p.read_text(encoding="utf-8")


def test_verify_script_exists():
    assert SCRIPT.is_file()


def test_context_builder_documents_verification_step():
    assert "verify_diff_capture" in _read(BUILD_CONTEXT)


def test_context_builder_references_fm17():
    assert "FM-17" in _read(CB)


def test_context_builder_runs_verification_before_dispatch():
    # The gate is worthless if it runs after reviewers. Pin the ordering intent.
    text = _read(CB)
    assert "before dispatching any reviewer" in text.lower()


def test_context_builder_documents_recapture_retry():
    # A one-liner stub mentioning keywords passes the basic guards but leaves
    # the recapture-once logic undefined. Pin the initial capture plus one retry.
    text = _read(BUILD_CONTEXT)
    assert text.count("payload, mismatch, divergences = capture(raw)") == 2


def test_context_builder_documents_script_failure_handling():
    # A failing build_context.py run must be a hard error, not a silent skip.
    assert "Error: build_context failed:" in _read(CB)


def test_context_builder_documents_abort_message_prefix():
    # The first line of the FM-17 abort message must appear verbatim so the
    # implementer cannot omit the message and still pass keyword guards.
    assert "Diff capture is unreliable" in _read(BUILD_CONTEXT)


def test_failure_modes_defines_fm17():
    text = _read(FM)
    assert "## 17." in text
    assert "verify_diff_capture" in text
    assert "FM-17" in text


def test_readme_lists_verify_script():
    assert "verify_diff_capture.py" in _read(README)


def test_context_builder_has_important_constraints_section():
    text = _read(CB)
    assert "## Important constraints" in text, (
        "SKILL.md must have an '## Important constraints' section for the FM-17 bullet"
    )


def test_context_builder_important_constraints_mentions_fm17():
    text = _read(CB)
    # Find the section and confirm the FM-17 gate bullet is inside it.
    idx = text.find("## Important constraints")
    assert idx != -1
    assert "FM-17" in text[idx:], (
        "FM-17 gate bullet must appear under '## Important constraints'"
    )
