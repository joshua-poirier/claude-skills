"""Content guard for the post-apply-generalist fix-induced-defect checks (issue #189).

Apply-mode fixes can introduce a never-raised exception class or break a docstring
invariant ("never raises"); the checks live in the prompt spec, so this pins them.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
POST_APPLY = REPO_ROOT / "adversarial-review" / "agents" / "post-apply-generalist.md"


def test_post_apply_has_fix_induced_defect_checks() -> None:
    text = " ".join(
        POST_APPLY.read_text(encoding="utf-8").split()
    )  # unwrap hard-wrapped lines
    for needle in (
        "Never-raised exception class introduced by the fix",
        "Docstring invariant contradicted by the fix",
        "never raises",
        "idempotent",
        # the bare slug also appears in the pre-existing Output Format section
        "Report as `maintainability-dead-code` at severity `low`.",
        "correctness-error-handling",
    ):
        assert needle in text, needle
