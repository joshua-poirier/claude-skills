"""Acceptance-criteria lock for issue #172.

reviewer-iac must keep flagging an IAM statement that lists an account-level
action (no resource-level permission support) while scoping ``Resource`` to a
specific ARN. In an Allow the grant is a silent no-op; in a Deny the deny never
applies. terraform validate/plan cannot surface it, so the guidance must stay
in the prompt and the controlled vocabulary must carry a dedicated slug.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
REVIEWER_IAC = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-iac.md"
REVIEWER_DOMAINS = (
    REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"
)

CANONICAL_SLUG = "iac-action-no-resource-level-scoping"


def test_vocabulary_has_no_resource_level_scoping_slug() -> None:
    assert REVIEWER_DOMAINS.is_file(), f"missing reference: {REVIEWER_DOMAINS}"
    text = REVIEWER_DOMAINS.read_text(encoding="utf-8")
    assert CANONICAL_SLUG in text, (
        f"reviewer-domains.md is missing the controlled-vocabulary slug "
        f"{CANONICAL_SLUG!r}; the meta-critic cannot categorize the finding "
        "without inventing an ad-hoc slug that breaks canonical_key dedup"
    )


def test_reviewer_iac_teaches_no_resource_level_scoping_check() -> None:
    assert REVIEWER_IAC.is_file(), f"missing agent: {REVIEWER_IAC}"
    text = REVIEWER_IAC.read_text(encoding="utf-8")
    # Substring guard (as in #171): the seed actions, the runtime-check tool,
    # the slug, the unique bullet title, and the frontmatter phrase.
    for token in (
        "logs:DescribeLogGroups",
        "s3:ListAllMyBuckets",
        "simulate-principal-policy",
        CANONICAL_SLUG,
        "Resource-scoped statement for an action with no resource-level support",
        "IAM actions that do not support resource-level scoping",
    ):
        assert token in text, (
            f"reviewer-iac.md no longer mentions {token!r}; the "
            "no-resource-level-scoping check (issue #172) has regressed out "
            "of the prompt"
        )
