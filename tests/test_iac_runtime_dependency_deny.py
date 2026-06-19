"""Acceptance-criteria lock for issue #171.

reviewer-iac must keep detecting an explicit Deny of a runtime-required
cross-action/cross-service dependency (e.g. Allow s3:PutObject to an SSE-KMS
bucket while Denying kms:GenerateDataKey). This is a runtime-only failure that
terraform validate/plan cannot surface, so the guidance must stay in the prompt
and the controlled vocabulary must carry a dedicated slug for the meta-critic.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
REVIEWER_IAC = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-iac.md"
REVIEWER_DOMAINS = (
    REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"
)

CANONICAL_SLUG = "iac-deny-breaks-runtime-dependency"


def test_vocabulary_has_runtime_dependency_slug() -> None:
    assert REVIEWER_DOMAINS.is_file(), f"missing reference: {REVIEWER_DOMAINS}"
    text = REVIEWER_DOMAINS.read_text(encoding="utf-8")
    assert CANONICAL_SLUG in text, (
        f"reviewer-domains.md is missing the controlled-vocabulary slug "
        f"{CANONICAL_SLUG!r}; the meta-critic cannot categorize the finding "
        "without inventing an ad-hoc slug that breaks canonical_key dedup"
    )


def test_reviewer_iac_teaches_runtime_dependency_check() -> None:
    assert REVIEWER_IAC.is_file(), f"missing agent: {REVIEWER_IAC}"
    text = REVIEWER_IAC.read_text(encoding="utf-8")
    # The check must name the canonical cross-service pair, the runtime tool,
    # and carry a unique affirmative sentinel phrase that cannot pre-exist and
    # only appears in the new Scope bullet's affirmative guidance context.
    # kms:Decrypt covers the multipart row; the sentinel phrase guards against
    # inverted or relocated guidance that still contains the action tokens.
    for token in (
        "kms:GenerateDataKey",
        "kms:Decrypt",
        "s3:PutObject",
        "simulate-principal-policy",
        "Deny of a runtime-required cross-action/cross-service dependency",
    ):
        assert token in text, (
            f"reviewer-iac.md no longer mentions {token!r}; the runtime-dependency "
            "Deny check (issue #171) has regressed out of the prompt"
        )
