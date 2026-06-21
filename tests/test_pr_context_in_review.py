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
    text = _read(CB)
    assert "gh pr view" in text
    assert "--json number,title,body,state" in text


def test_context_builder_documents_pr_context_field():
    assert "pr_context" in _read(CB)


def test_context_builder_omits_pr_context_silently_when_no_pr():
    text = _read(CB)
    lower = text.lower()
    assert "pr_context" in text
    assert "omit" in lower
    assert "no open pr" in lower or "non-zero" in lower


def test_context_builder_step9e_omit_terms_in_proximity():
    """Pin that non-zero, omit, and pr_context all appear in the Step 9e block.

    Split on '## Step ' headings and assert all three terms appear together in
    the block that starts with 'Step 9e', so a future edit cannot move the
    omission prose outside that section without breaking this guard.
    """
    text = _read(CB)
    # Split into per-step sections
    sections = text.split("## Step ")
    step9e_blocks = [s for s in sections if s.startswith("9e")]
    assert step9e_blocks, "Step 9e section not found in context-builder SKILL.md"
    block = step9e_blocks[0].lower()
    assert "non-zero" in block or "exits non-zero" in block
    assert "omit" in block
    assert "pr_context" in block


def test_context_builder_references_issue_79():
    assert "#79" in _read(CB)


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
