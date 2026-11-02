"""Contract tests for the optional `guidance_section` field (issue #525)."""

from __future__ import annotations

import copy
import importlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
AR = REPO_ROOT / "adversarial-review"
sys.path.insert(0, str(AR / "scripts"))

validate_shapes = importlib.import_module("validate_shapes")
validate_meta_critic_output = validate_shapes.validate_meta_critic_output
validate_reviewer_issue = validate_shapes.validate_reviewer_issue

FIXTURE = json.loads(
    (REPO_ROOT / "tests" / "fixtures" / "guidance_section_roundtrip.json").read_text()
)


def test_reviewer_payload_roundtrips_with_field() -> None:
    payload = json.loads(json.dumps(FIXTURE["reviewer_payload"]))
    validate_reviewer_issue(payload)
    assert [i["guidance_section"] for i in payload["issues"]] == [
        "crlf-text-mode",
        "general",
    ]


def test_meta_critic_payload_roundtrips_with_field() -> None:
    payload = json.loads(json.dumps(FIXTURE["meta_critic_payload"]))
    validate_meta_critic_output(payload)
    assert payload["curated_issues"][0]["guidance_section"] == "crlf-text-mode"


def test_field_is_optional() -> None:
    reviewer = copy.deepcopy(FIXTURE["reviewer_payload"])
    for issue in reviewer["issues"]:
        del issue["guidance_section"]
    validate_reviewer_issue(reviewer)
    meta = copy.deepcopy(FIXTURE["meta_critic_payload"])
    del meta["curated_issues"][0]["guidance_section"]
    validate_meta_critic_output(meta)


def test_merge_case_prefers_non_general() -> None:
    case = FIXTURE["merge_case"]
    tags = case["source_tags"]
    # Contract from meta-critic.md: prefer non-general, then first-listed.
    expected = next((t for t in tags if t != "general"), tags[0])
    assert expected == case["expected"]


def test_field_documented_in_all_contract_files() -> None:
    schema = (AR / "references" / "output-schema.md").read_text()
    # §1 raw issue, §2 curated issue, §3 curated record
    assert schema.count('"guidance_section"') >= 3
    for rel in ("agents/reviewer-generalist.md", "agents/meta-critic.md"):
        assert '"guidance_section"' in (AR / rel).read_text(), rel
