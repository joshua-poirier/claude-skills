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
BULLET_TITLE = "Resource-scoped statement for an action with no resource-level support"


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
    assert "IAM actions that do not support resource-level scoping" in text, (
        "reviewer-iac.md frontmatter description no longer mentions the "
        "no-resource-level-scoping check (issue #172)"
    )
    # Scope the remaining assertions to this check's own bullet (heading up to
    # the next top-level bullet) so a token that also appears elsewhere in the
    # file (e.g. simulate-principal-policy in the #171 bullet) cannot mask
    # deletion of the new rules.
    start = text.find(f"- **{BULLET_TITLE}**")
    assert start != -1, f"reviewer-iac.md is missing the {BULLET_TITLE!r} bullet"
    end = text.find("\n- **", start + 1)
    bullet = text[start : end if end != -1 else len(text)]
    for token in (
        "| `logs:DescribeLogGroups` |",
        "| `s3:ListAllMyBuckets` |",
        "**When to flag:**",
        "**Narrowing — do not flag when:**",
        "**Severity and suggestion:**",
        "`aws iam simulate-principal-policy`",
        CANONICAL_SLUG,
    ):
        assert token in bullet, (
            f"the {BULLET_TITLE!r} bullet in reviewer-iac.md no longer "
            f"contains {token!r}; the no-resource-level-scoping check "
            "(issue #172) has regressed out of the prompt"
        )
