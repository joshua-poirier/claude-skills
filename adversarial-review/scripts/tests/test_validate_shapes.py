import re
from pathlib import Path
from typing import Any

import pytest
from run_metrics import build_record
from validate_shapes import (
    _VALID_DISPOSITIONS,
    _VALID_REVIEWERS,
    _VALID_SEVERITIES,
    _VALID_SIDES,
    _VALID_VERDICTS,
    _validate_location,
    validate_issue_verdict,
    validate_issue_verdicts,
    validate_meta_critic_output,
    validate_reviewer_issue,
    validate_run_metrics_record,
)

AR = Path(__file__).resolve().parents[2]
SCHEMA_DOC = AR / "references" / "output-schema.md"
DOMAINS = AR / "references" / "reviewer-domains.md"
META_CRITIC = AR / "agents" / "meta-critic.md"


# meta-critic.md inlines its own copy of the §2 schema block, so it is parsed
# alongside output-schema.md -- the single-vocabulary assertion below then
# keeps the copy from drifting from the source of truth.
#
# Every `"reviewer": "a | b"` JSON descriptor across these files is
# deliberately pinned to the five reviewer-agent names. The synthetic
# tolerances (verification-gate in §1, plus meta-critic in §2 sources[]) live
# in each section's prose rules, NOT in the descriptors -- widening a
# descriptor to 6 or 7 names will fire the conflicting-vocabularies assertion.
_SCHEMA_SOURCES = (SCHEMA_DOC, META_CRITIC)


def _documented_enum(field: str) -> set[str]:
    """The alternation vocabulary the schema documents declare for `field`.

    The docs' JSON blocks carry type-descriptor strings, so enums read as e.g.
    `"side": "new | old"`. Descriptors without a `|` (§7 pins `"side": "new"`,
    §2's conflicting_sources uses `"reviewer": "string"`) are skipped; every
    alternation for a field, in every document, must agree.
    """
    found = {
        frozenset(descriptor.split(" | "))
        for path in _SCHEMA_SOURCES
        for descriptor in re.findall(
            rf'"{field}": "([^"]+)"', path.read_text(encoding="utf-8")
        )
        if " | " in descriptor
    }
    assert found, f"no vocabulary documented for {field!r}"
    assert len(found) == 1, (
        f"conflicting vocabularies documented for {field!r}: {found}"
    )
    return set(next(iter(found)))


def _documented_categories() -> set[str]:
    """The root_cause_category slugs reviewer-domains.md defines."""
    return set(
        re.findall(
            r"^\| `([a-z0-9-]+)` \|", DOMAINS.read_text(encoding="utf-8"), re.MULTILINE
        )
    )


# --- Drift guards: the validator's vocabularies vs the documents they encode.
# Without these, the hand-written fixtures below only prove the validator
# agrees with itself (issue #386's actual ask is docs/emitter drift detection).


def test_valid_severities_match_schema_doc():
    assert _VALID_SEVERITIES == _documented_enum("severity")


def test_valid_reviewers_match_schema_doc():
    assert _VALID_REVIEWERS == _documented_enum("reviewer")


def test_valid_reviewers_match_agent_prompts():
    """Pin the vocabulary to the emitters, not just to the docs.

    Without this, a new reviewer agent whose author forgets output-schema.md
    leaves doc, validator and reality all disagreeing with a green suite --
    the exact drift issue #386 exists to catch.
    """
    emitted: set[str] = set()
    for prompt in sorted((AR / "agents").glob("reviewer-*.md")):
        emitted.update(
            # [a-z_-]: current wire names use underscores (iac_ci), but a
            # hyphenated one would otherwise be dropped silently.
            re.findall(r'"reviewer": "([a-z_-]+)",', prompt.read_text(encoding="utf-8"))
        )
    assert _VALID_REVIEWERS == emitted


def test_valid_sides_match_schema_doc():
    assert _VALID_SIDES == _documented_enum("side")


def test_valid_dispositions_match_schema_doc():
    assert _VALID_DISPOSITIONS == _documented_enum("disposition")


def test_valid_verdicts_match_schema_doc():
    assert _VALID_VERDICTS == _documented_enum("verdict")


def test_synthetic_reviewer_names_are_still_emitted():
    """The two names outside the five-reviewer enum must stay documented.

    If either emitter stops producing its synthetic name, the extra tolerance
    in _VALID_ISSUE_REVIEWERS / _VALID_SOURCE_REVIEWERS should be dropped too.
    """
    assert "verification-gate" in SCHEMA_DOC.read_text(encoding="utf-8")
    assert '"reviewer": "meta-critic"' in META_CRITIC.read_text(encoding="utf-8")


def test_documented_categories_parse_is_complete():
    """The §2 category parse must capture every vocabulary row, not merely many.

    A silently dropped row makes validate_meta_critic_output reject a valid
    slug, so compare the strict parse against an independent count of table
    body rows (excluding the header and the |---| separator).
    """
    rows = [
        line
        for line in DOMAINS.read_text(encoding="utf-8").splitlines()
        if line.startswith("| ") and not line.startswith(("| Value |", "|---"))
    ]
    categories = _documented_categories()
    assert len(categories) == len(rows)
    assert "tooling-verification-failure" in categories


def _valid_location():
    return {"file": "src/app.py", "side": "new", "start_line": 10, "end_line": 12}


def test_validate_location_accepts_valid_location():
    _validate_location(_valid_location(), "ctx")  # must not raise


def test_validate_location_rejects_non_dict():
    with pytest.raises(ValueError, match="location"):
        _validate_location("not a dict", "ctx")


def test_validate_location_rejects_missing_file():
    loc = _valid_location()
    del loc["file"]
    with pytest.raises(ValueError, match="file"):
        _validate_location(loc, "ctx")


def test_validate_location_rejects_bad_side():
    loc = _valid_location()
    loc["side"] = "sideways"
    with pytest.raises(ValueError, match="side"):
        _validate_location(loc, "ctx")


def test_validate_location_rejects_non_integer_line():
    loc = _valid_location()
    loc["start_line"] = "10"
    with pytest.raises(ValueError, match="start_line"):
        _validate_location(loc, "ctx")


def _valid_reviewer_issue():
    return {
        "reviewer": "generalist",
        "issues": [
            {
                "source_issue_id": "r1",
                "severity": "high",
                "title": "Unchecked None",
                "explanation": "Crashes on empty input",
                "suggestion": "Add a guard",
                "location": _valid_location(),
            }
        ],
    }


def test_validate_reviewer_issue_accepts_valid_payload():
    validate_reviewer_issue(_valid_reviewer_issue())  # must not raise


def test_validate_reviewer_issue_rejects_bad_reviewer_name():
    payload = _valid_reviewer_issue()
    payload["reviewer"] = "not-a-reviewer"
    with pytest.raises(ValueError, match="reviewer"):
        validate_reviewer_issue(payload)


@pytest.mark.parametrize(
    "reviewer",
    # Spelled out rather than derived from _VALID_ISSUE_REVIEWERS: a test that
    # iterates the constant under test can only ever agree with itself.
    ["generalist", "security", "architecture", "iac", "iac_ci", "verification-gate"],
)
def test_validate_reviewer_issue_accepts_every_emitter(reviewer: str):
    """verification-gate is the controller re-presenting §7 findings as §1."""
    payload = _valid_reviewer_issue()
    payload["reviewer"] = reviewer
    validate_reviewer_issue(payload)  # must not raise


def test_validate_reviewer_issue_rejects_meta_critic_reviewer():
    """meta-critic appears in §2 sources[], never as a §1 payload emitter."""
    payload = _valid_reviewer_issue()
    payload["reviewer"] = "meta-critic"
    with pytest.raises(ValueError, match="payload.reviewer"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_rejects_non_string_reviewer():
    payload: dict[str, Any] = _valid_reviewer_issue()
    payload["reviewer"] = ["generalist"]
    with pytest.raises(ValueError, match="reviewer"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_rejects_bad_severity():
    payload: dict[str, Any] = _valid_reviewer_issue()
    payload["issues"][0]["severity"] = "urgent"
    with pytest.raises(ValueError, match="severity"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_rejects_duplicate_source_issue_id():
    payload: dict[str, Any] = _valid_reviewer_issue()
    payload["issues"].append(dict(payload["issues"][0]))
    with pytest.raises(ValueError, match="not unique"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_accepts_missing_prior_issue_actions():
    payload = _valid_reviewer_issue()
    assert "prior_issue_actions" not in payload
    validate_reviewer_issue(payload)  # must not raise -- key is optional


def test_validate_reviewer_issue_rejects_withdrawn_without_justification():
    payload = _valid_reviewer_issue()
    payload["prior_issue_actions"] = [{"issue_id": "AR-1", "disposition": "withdrawn"}]
    with pytest.raises(ValueError, match="justification"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_rejects_dangling_superseded_replacement():
    payload = _valid_reviewer_issue()
    payload["prior_issue_actions"] = [
        {
            "issue_id": "AR-1",
            "disposition": "superseded",
            "replacement_source_issue_id": "does-not-exist",
        }
    ]
    with pytest.raises(ValueError, match="does not match"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_accepts_valid_superseded_replacement():
    payload = _valid_reviewer_issue()
    payload["prior_issue_actions"] = [
        {
            "issue_id": "AR-1",
            "disposition": "superseded",
            "replacement_source_issue_id": "r1",
        }
    ]
    validate_reviewer_issue(payload)  # must not raise


def test_validate_reviewer_issue_rejects_non_dict_payload():
    with pytest.raises(ValueError, match="must be an object"):
        validate_reviewer_issue(["not", "a", "dict"])


def test_validate_reviewer_issue_rejects_non_list_issues():
    payload = _valid_reviewer_issue()
    payload["issues"] = "none"
    with pytest.raises(ValueError, match="issues"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_rejects_non_dict_issue_entry():
    payload: dict[str, Any] = _valid_reviewer_issue()
    payload["issues"] = ["not a dict"]
    with pytest.raises(ValueError, match=r"issues\[0\]"):
        validate_reviewer_issue(payload)


def test_validate_reviewer_issue_rejects_non_list_prior_issue_actions():
    payload = _valid_reviewer_issue()
    payload["prior_issue_actions"] = "none"
    with pytest.raises(ValueError, match="prior_issue_actions"):
        validate_reviewer_issue(payload)


def _valid_meta_critic_output() -> dict[str, Any]:
    return {
        "curated_issues": [
            {
                "root_cause_category": "correctness-null-handling",
                "severity": "high",
                "title": "Unchecked None",
                "explanation": "Crashes on empty input",
                "suggestion": "Add a guard",
                "location": _valid_location(),
                "sources": [
                    {"reviewer": "generalist", "source_issue_id": "r1", "round": 1}
                ],
            }
        ],
        "round_summary": "One issue found.",
        "conflicts_resolved": [],
    }


def test_validate_meta_critic_output_accepts_valid_payload():
    validate_meta_critic_output(_valid_meta_critic_output())  # must not raise


def test_validate_meta_critic_output_rejects_empty_sources():
    payload = _valid_meta_critic_output()
    payload["curated_issues"][0]["sources"] = []
    with pytest.raises(ValueError, match="sources"):
        validate_meta_critic_output(payload)


def test_validate_meta_critic_output_rejects_bad_source_reviewer():
    payload = _valid_meta_critic_output()
    payload["curated_issues"][0]["sources"][0]["reviewer"] = "not-a-reviewer"
    with pytest.raises(ValueError, match=r"sources\[0\]\.reviewer"):
        validate_meta_critic_output(payload)


@pytest.mark.parametrize(
    "reviewer",
    ["generalist", "iac_ci", "verification-gate", "meta-critic"],
)
def test_validate_meta_critic_output_accepts_every_source_reviewer(reviewer: str):
    """Includes the synthetic verification-gate and meta-critic attributions."""
    payload = _valid_meta_critic_output()
    payload["curated_issues"][0]["sources"][0]["reviewer"] = reviewer
    validate_meta_critic_output(payload)  # must not raise


def test_validate_meta_critic_output_rejects_unknown_root_cause_category():
    payload = _valid_meta_critic_output()
    payload["curated_issues"][0]["root_cause_category"] = "made-up-slug"
    with pytest.raises(ValueError, match="reviewer-domains.md vocabulary"):
        validate_meta_critic_output(
            payload, allowed_categories=_documented_categories()
        )


def test_validate_meta_critic_output_fixture_category_is_documented():
    """The fixture's category is a real slug, so the check above tests the rule."""
    validate_meta_critic_output(
        _valid_meta_critic_output(), allowed_categories=_documented_categories()
    )  # must not raise


def test_validate_meta_critic_output_skips_category_check_without_vocabulary():
    payload = _valid_meta_critic_output()
    payload["curated_issues"][0]["root_cause_category"] = "made-up-slug"
    validate_meta_critic_output(payload)  # must not raise -- opt-in check


def test_validate_meta_critic_output_rejects_missing_root_cause_category():
    payload = _valid_meta_critic_output()
    del payload["curated_issues"][0]["root_cause_category"]
    with pytest.raises(ValueError, match="root_cause_category"):
        validate_meta_critic_output(payload)


def test_validate_meta_critic_output_accepts_populated_conflicts_resolved():
    payload = _valid_meta_critic_output()
    payload["conflicts_resolved"] = [
        {
            "conflicting_sources": [
                {"reviewer": "generalist", "source_issue_id": "r1"}
            ],
            "resolution": "Kept the higher-severity finding.",
        }
    ]
    validate_meta_critic_output(payload)  # must not raise


def test_validate_meta_critic_output_rejects_missing_round_summary():
    payload = _valid_meta_critic_output()
    del payload["round_summary"]
    with pytest.raises(ValueError, match="round_summary"):
        validate_meta_critic_output(payload)


def test_validate_meta_critic_output_rejects_non_dict_payload():
    with pytest.raises(ValueError, match="must be an object"):
        validate_meta_critic_output(["not", "a", "dict"])


def test_validate_meta_critic_output_rejects_non_list_curated_issues():
    payload = _valid_meta_critic_output()
    payload["curated_issues"] = "none"
    with pytest.raises(ValueError, match="curated_issues"):
        validate_meta_critic_output(payload)


def test_validate_meta_critic_output_rejects_non_dict_curated_issue_entry():
    payload = _valid_meta_critic_output()
    payload["curated_issues"] = ["not a dict"]
    with pytest.raises(ValueError, match=r"curated_issues\[0\]"):
        validate_meta_critic_output(payload)


def test_validate_meta_critic_output_rejects_non_list_sources():
    payload = _valid_meta_critic_output()
    payload["curated_issues"][0]["sources"] = "none"
    with pytest.raises(ValueError, match="sources"):
        validate_meta_critic_output(payload)


def test_validate_meta_critic_output_rejects_non_list_conflicts_resolved():
    payload = _valid_meta_critic_output()
    payload["conflicts_resolved"] = "none"
    with pytest.raises(ValueError, match="conflicts_resolved"):
        validate_meta_critic_output(payload)


def test_validate_issue_verdict_accepts_valid_accepted():
    valid = {"issue_id": "AR-1-001", "verdict": "accepted"}
    validate_issue_verdict(valid)  # must not raise


def test_validate_issue_verdict_rejects_non_dict():
    with pytest.raises(ValueError, match="must be an object"):
        validate_issue_verdict(["not", "a", "dict"])


def test_validate_issue_verdict_rejects_bad_verdict_value():
    with pytest.raises(ValueError, match="verdict"):
        validate_issue_verdict({"issue_id": "AR-1-001", "verdict": "maybe"})


def test_validate_issue_verdict_rejects_rejected_without_justification():
    with pytest.raises(ValueError, match="justification"):
        validate_issue_verdict({"issue_id": "AR-1-001", "verdict": "rejected"})


def test_validate_issue_verdict_rejects_deferred_without_justification():
    with pytest.raises(ValueError, match="justification"):
        validate_issue_verdict({"issue_id": "AR-1-001", "verdict": "deferred"})


def test_validate_issue_verdict_rejects_modified_without_implementer_notes():
    with pytest.raises(ValueError, match="implementer_notes"):
        validate_issue_verdict({"issue_id": "AR-1-001", "verdict": "modified"})


def test_validate_issue_verdict_accepts_modified_with_notes():
    validate_issue_verdict(
        {
            "issue_id": "AR-1-001",
            "verdict": "modified",
            "implementer_notes": "Applied a narrower fix.",
        }
    )  # must not raise


def test_validate_issue_verdict_rejects_non_string_optional_field():
    """Optional fields are type-checked when supplied, not only when required."""
    with pytest.raises(ValueError, match="implementer_notes"):
        validate_issue_verdict(
            {"issue_id": "AR-1-001", "verdict": "accepted", "implementer_notes": 42}
        )


def test_validate_issue_verdict_rejects_null_justification_on_accepted():
    with pytest.raises(ValueError, match="justification"):
        validate_issue_verdict(
            {"issue_id": "AR-1-001", "verdict": "accepted", "justification": None}
        )


def test_validate_issue_verdict_accepts_optional_notes_on_accepted():
    validate_issue_verdict(
        {
            "issue_id": "AR-1-001",
            "verdict": "accepted",
            "implementer_notes": "Applied as suggested.",
        }
    )  # must not raise -- optional for accepted per §4


def test_validate_issue_verdicts_rejects_non_array():
    with pytest.raises(ValueError, match="array"):
        validate_issue_verdicts({"issue_id": "AR-1-001", "verdict": "accepted"})


def test_validate_issue_verdicts_prefixes_index_on_failure():
    with pytest.raises(ValueError, match=r"verdicts\[1\]"):
        validate_issue_verdicts(
            [
                {"issue_id": "AR-1-001", "verdict": "accepted"},
                {"issue_id": "AR-1-002", "verdict": "rejected"},
            ]
        )


def test_validate_issue_verdicts_accepts_valid_array():
    validate_issue_verdicts(
        [
            {"issue_id": "AR-1-001", "verdict": "accepted"},
            {
                "issue_id": "AR-1-002",
                "verdict": "rejected",
                "justification": "Not a real bug.",
            },
        ]
    )  # must not raise


def _valid_run_metrics_record():
    return build_record(
        run_id="20260604T143022",
        plugin="adversarial-review",
        mode="apply",
        outcome="converged-clean",
        detail={"rounds_run": 1},
    )


def test_validate_run_metrics_record_accepts_valid_record():
    validate_run_metrics_record(_valid_run_metrics_record())  # must not raise


def test_validate_run_metrics_record_rejects_bad_mode():
    bad_record = _valid_run_metrics_record()
    bad_record["mode"] = "bogus"
    with pytest.raises(ValueError, match="mode"):
        validate_run_metrics_record(bad_record)
