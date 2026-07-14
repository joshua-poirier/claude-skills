"""Content guard for the referenced-skill-docs enrichment wiring (issue #157).

The cross-skill spec-verification enrichment spans three prompt/doc files:
  - reviewer-generalist.md          : consumes referenced_skill_docs at review time
  - context-builder/SKILL.md        : documents building the referenced_skill_docs field
  - review-loop-controller/SKILL.md : documents forwarding referenced_skill_docs

A future edit that drops referenced_skill_docs from any of these would
silently break the enrichment pipeline. This test file pins those sentinels
so any such regression is caught immediately in CI.

Mirrors the style of test_stale_base_overlap.py.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

GENERALIST = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-generalist.md"
CONTEXT_BUILDER_SKILL = (
    REPO_ROOT / "adversarial-review" / "skills" / "context-builder" / "SKILL.md"
)
CONTROLLER_SKILL = (
    REPO_ROOT / "adversarial-review" / "skills" / "review-loop-controller" / "SKILL.md"
)


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def test_generalist_documents_referenced_skill_docs() -> None:
    assert "referenced_skill_docs" in _read(GENERALIST), (
        "reviewer-generalist.md must document consuming the "
        "referenced_skill_docs enrichment field (issue #157)"
    )


def test_context_builder_skill_documents_referenced_skill_docs() -> None:
    assert "referenced_skill_docs" in _read(CONTEXT_BUILDER_SKILL), (
        "context-builder/SKILL.md must document constructing the "
        "referenced_skill_docs enrichment field (issue #157)"
    )


def test_controller_skill_documents_referenced_skill_docs() -> None:
    assert "referenced_skill_docs" in _read(CONTROLLER_SKILL), (
        "review-loop-controller/SKILL.md must document forwarding "
        "referenced_skill_docs to the generalist reviewer (issue #157)"
    )


import sys  # noqa: E402

sys.path.insert(0, str(REPO_ROOT / "adversarial-review" / "scripts"))

from detect_skill_references import detect_skill_references  # noqa: E402
from verify_architecture_docs import verify_architecture_docs  # noqa: E402

_REAL_SKILL_MAP = {
    "review-loop-controller": (
        "adversarial-review/skills/review-loop-controller/SKILL.md"
    ),
    "implement-review": "adversarial-review/skills/implement-review/SKILL.md",
    "context-builder": "adversarial-review/skills/context-builder/SKILL.md",
}


def test_worked_example_end_to_end() -> None:
    """PR #155 / ticket #157 worked example, run for real instead of asserted
    only in prose: a diff to review-loop-controller/SKILL.md backtick-referencing
    `implement-review` must yield a referenced_skill_docs entry with that
    skill's real on-disk content, unmangled.
    """
    diff_payload = {
        "base_ref": "origin/main",
        "round": 1,
        "files": [
            {
                "path": "adversarial-review/skills/review-loop-controller/SKILL.md",
                "side": "new",
                "hunks": [
                    {
                        "start_line": 1,
                        "end_line": 1,
                        "content": [
                            "a forced round has no open issues, so the next "
                            "`implement-review` pass makes no changes"
                        ],
                    }
                ],
                "renamed_from": None,
            }
        ],
    }

    referenced = detect_skill_references(diff_payload, _REAL_SKILL_MAP)
    assert referenced == ["implement-review"]

    real_path = _REAL_SKILL_MAP["implement-review"]
    real_content = (REPO_ROOT / real_path).read_text(encoding="utf-8")
    docs = [{"path": real_path, "content": real_content} for name in referenced]
    result = verify_architecture_docs(docs, repo_root=str(REPO_ROOT))

    assert len(result["architecture_docs"]) == 1
    fetched = result["architecture_docs"][0]
    assert fetched["path"] == real_path
    assert fetched.get("content_integrity") != "suspect"
    assert fetched["content"] == real_content
