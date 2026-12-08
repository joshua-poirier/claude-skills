"""Content guard for PR-description-in-review-context (issue #79).

When an open PR exists for the current branch, context-builder fetches the PR
via `gh pr view` and threads a top-level `pr_context` field to the generalist
reviewer ONLY. These checks pin the wiring across context-builder, the
controller, and the generalist prompt so a later edit cannot silently drop it.
They also assert the security and architecture reviewer prompts stay free of
pr_context (acceptance criterion: those prompts are not changed).
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CB = REPO_ROOT / "adversarial-review" / "skills" / "context-builder" / "SKILL.md"
BUILD_CONTEXT = REPO_ROOT / "adversarial-review" / "scripts" / "build_context.py"
CTRL = (
    REPO_ROOT / "adversarial-review" / "skills" / "review-loop-controller" / "SKILL.md"
)
GEN = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-generalist.md"
SEC = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-security.md"
ARCH = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-architecture.md"
CONTRACTS = REPO_ROOT / "adversarial-review" / "references" / "contracts.md"


def _read(p: Path) -> str:
    assert p.is_file(), f"expected file missing: {p}"
    return p.read_text(encoding="utf-8")


# --- context-builder ---------------------------------------------------------


def test_context_builder_runs_gh_pr_view():
    text = _read(BUILD_CONTEXT)
    assert '"gh", "pr", "view"' in text
    assert "--json" in text
    assert "number,title,body,state" in text


def test_context_builder_documents_pr_context_field():
    assert "pr_context" in _read(CB)


def test_context_builder_omits_pr_context_silently_when_no_pr():
    text = _read(BUILD_CONTEXT)
    assert "pr_context" in text
    assert "omitted — gh exited" in text
    assert "omitted — PR state is" in text


# --- controller threading ----------------------------------------------------


def test_controller_threads_pr_context():
    assert "pr_context" in _read(CTRL)


def test_controller_restricts_pr_context_to_generalist():
    text = _read(CTRL)
    lower = text.lower()
    assert "pr_context" in text
    assert "only" in lower and "generalist" in lower


# --- generalist prompt -------------------------------------------------------


def test_generalist_documents_pr_context_input():
    assert "pr_context" in _read(GEN)


def test_generalist_has_pr_description_consistency_section():
    assert "PR Description Consistency" in _read(GEN)


def test_generalist_anchors_findings_to_diff_not_pr_body():
    text = _read(GEN)
    lower = text.lower()
    assert "diff.files" in text
    assert "not to the pr body" in lower or "not the pr body" in lower


def test_generalist_references_issue_79():
    assert "#79" in _read(GEN)


# --- security / architecture prompts must stay unchanged ---------------------


def test_security_prompt_has_no_pr_context():
    assert "pr_context" not in _read(SEC)


def test_architecture_prompt_has_no_pr_context():
    assert "pr_context" not in _read(ARCH)


# --- contracts doc -----------------------------------------------------------


def test_contracts_documents_pr_context():
    assert "pr_context" in _read(CONTRACTS)
