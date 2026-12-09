"""Content guard for the reviewer-iac lifecycle-protection scope (issue #169).

Gap 1: KMS CMKs and other irreversibly-stateful resources must appear in the
lifecycle-protection resource set. Gap 2 sentinels are added in later tasks.
The checks live in prompt specs, so this test pins the guidance against edits.
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
IAC = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-iac.md"

# aws_kms_key is the incident-critical type (substra#618). The others are the
# "also consider" set from the ticket — irreversibly-stateful resources.
REQUIRED_RESOURCE_TYPES = [
    "aws_kms_key",
    "aws_efs_file_system",
    "aws_neptune_cluster",
    "aws_docdb_cluster",
    "aws_msk_cluster",
    "aws_rds_cluster",
]


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("resource_type", REQUIRED_RESOURCE_TYPES)
def test_iac_lists_irreversible_stateful_resource(resource_type: str) -> None:
    assert resource_type in _read(IAC), (
        f"reviewer-iac.md must list `{resource_type}` in the lifecycle-protection "
        f"resource set (issue #169 Gap 1)"
    )


NEW_SLUG = "iac-removed-lifecycle-protection"


def test_iac_consumes_lifecycle_protection_removals_field():
    text = _read(IAC)
    assert "lifecycle_protection_removals" in text, (
        "reviewer-iac.md must document consuming the lifecycle_protection_removals "
        "enrichment field (issue #169 Gap 2)"
    )


def test_iac_describes_removal_detection():
    text = _read(IAC).lower()
    # the prompt must describe flagging REMOVAL of an existing protection,
    # not just missing-on-new
    assert "remov" in text and "prevent_destroy" in text
    assert "deletion_protection" in text and "termination_protection" in text


def test_iac_references_new_slug():
    assert NEW_SLUG in _read(IAC), f"reviewer-iac.md must reference `{NEW_SLUG}`"


DOMAINS = REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"
META_CRITIC = REPO_ROOT / "adversarial-review" / "agents" / "meta-critic.md"


def test_new_slug_in_vocabulary():
    assert NEW_SLUG in _read(DOMAINS), f"controlled vocabulary must define `{NEW_SLUG}`"


def test_meta_critic_pins_new_slug():
    assert NEW_SLUG in _read(META_CRITIC), (
        "meta-critic must pin the removed-lifecycle-protection category for stable "
        "canonical_key"
    )
