"""Content guard for the IAM explicit-Deny action-family completeness check.

Regression guard for issue #164 — reviewers named only canonical exemplar
actions in an explicit S3 Deny list and missed the rest of the action family
(object ACL/tag reads, multipart enumeration, bucket-configuration reads).
The check lives in reviewer prompt specs, so this test asserts the sentinel
guidance and the new controlled-vocabulary slug survive future edits.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
AR = REPO_ROOT / "adversarial-review"

SECURITY = AR / "agents" / "reviewer-security.md"
IAC = AR / "agents" / "reviewer-iac.md"
DOMAINS = AR / "references" / "reviewer-domains.md"
META_CRITIC = AR / "agents" / "meta-critic.md"

NEW_SLUG = "missing-control-incomplete-deny"

# One representative action per S3 family — guards that each family appears in the
# reviewer prompts.
# Using one rep per family ensures removing an entire family row still fails the test
# (PR #619 regression).
FAMILY_ACTIONS = [
    # Object read family (unique — not a prefix of any other listed action)
    "s3:GetObjectAttributes",
    "s3:GetObjectAcl",  # Object ACL/tag read family
    # Object mutation family (unique — not a prefix of any other listed action)
    "s3:RestoreObject",
    "s3:ListMultipartUploadParts",  # Multipart family
    "s3:GetBucketPolicy",  # Bucket-configuration read family
]


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("reviewer_path", [SECURITY, IAC])
def test_reviewer_describes_explicit_deny_family_walk(reviewer_path: Path) -> None:
    text = _read(reviewer_path).lower()
    assert "explicit-deny" in text or "explicit deny" in text, (
        f"{reviewer_path.name} must describe the explicit-Deny completeness check"
    )
    assert "action family" in text or "action-family" in text, (
        f"{reviewer_path.name} must instruct walking the action family"
    )


def _extract_s3_family_table(path: Path) -> str:
    text = _read(path).replace("\r\n", "\n")
    m = re.search(
        r"\| Family \| Actions to verify present \|.*?(?=\n(?![ \t]*\|)|\Z)",
        text,
        re.DOTALL,
    )
    assert m, (
        f"{path.name} is missing the '| Family | Actions to verify present |' table"
    )
    table = m.group(0).strip()
    rows = [ln for ln in table.splitlines() if re.match(r"[ \t]*\|[^|\-]", ln)]
    assert len(rows) >= 6, (
        f"{path.name} S3 action-family table has only {len(rows)} non-separator row(s) "
        f"(expected header + 5 family rows = 6). Table may be truncated."
    )
    return table


@pytest.mark.parametrize("reviewer_path", [SECURITY, IAC])
def test_reviewer_names_family_exemplars(reviewer_path: Path) -> None:
    table_text = _extract_s3_family_table(reviewer_path)
    missing = [a for a in FAMILY_ACTIONS if a not in table_text]
    assert not missing, (
        f"{reviewer_path.name} missing family exemplars in S3 action family table: "
        f"{missing}"
    )


def test_new_slug_in_vocabulary() -> None:
    assert NEW_SLUG in _read(DOMAINS), f"controlled vocabulary must define `{NEW_SLUG}`"


def test_reviewers_reference_new_slug() -> None:
    for path in (SECURITY, IAC):
        assert NEW_SLUG in _read(path), f"{path.name} must reference `{NEW_SLUG}`"


def test_meta_critic_pins_new_slug() -> None:
    assert NEW_SLUG in _read(META_CRITIC), (
        "meta-critic must pin the incomplete-Deny category for stable canonical_key"
    )


def test_s3_family_tables_are_identical() -> None:
    sec_table = _extract_s3_family_table(SECURITY)
    iac_table = _extract_s3_family_table(IAC)
    assert sec_table == iac_table, (
        "S3 action family table in reviewer-security.md and reviewer-iac.md have "
        "diverged. "
        "Keep them in sync or extract to a shared reference file."
    )
