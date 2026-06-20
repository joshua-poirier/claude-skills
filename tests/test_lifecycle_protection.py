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
