"""Wire-shape validators for the adversarial-review payload shapes documented
in adversarial-review/references/output-schema.md.

Covers the four shapes actually emitted across a process boundary by an
agent or script: §1 Raw Reviewer Issue, §2 Meta-Critic Output, §4 Issue
Verdict, and §6 Run Metrics Record. §3 (Curated Issue), §5 (Run State
Files), and §7 (Verification Gate Finding Payload) are controller-internal
derived/config records, not raw wire payloads from an external emitter, and
are out of scope.

Each validator raises ValueError on the first violation found, with a
field-scoped message (e.g. "payload.issues[2].severity must be one of
[...], got 'urgent'") so a caller gets a specific diagnosis instead of a
generic parse failure. Exception: validate_run_metrics_record is a
re-export of run_metrics.validate_record and lacks the top-level
isinstance guard the other three validators have, so it may raise
TypeError instead of ValueError if the top-level input isn't a dict.
"""

from __future__ import annotations

import json
from typing import Any, cast

from run_metrics import validate_record as validate_run_metrics_record

__all__ = [
    "extract_json_object",
    "validate_reviewer_issue",
    "validate_meta_critic_output",
    "validate_issue_verdict",
    "validate_issue_verdicts",
    "validate_run_metrics_record",
]

_VALID_SEVERITIES = {"critical", "high", "medium", "low", "info"}
# The five real reviewer agents that emit a §1 payload of their own accord.
_VALID_REVIEWERS = {"generalist", "security", "architecture", "iac", "iac_ci"}
# The controller re-presents verification-gate findings (§7) to the meta-critic
# as a §1-shaped payload with reviewer="verification-gate"
# (references/controller-verification-gate.md).
_VALID_ISSUE_REVIEWERS = _VALID_REVIEWERS | {"verification-gate"}
# The meta-critic additionally attributes its own self-review and
# prompt_defense_missing escalation entries to reviewer="meta-critic"
# (agents/meta-critic.md), so §2 sources[] tolerates one more name than §1.
_VALID_SOURCE_REVIEWERS = _VALID_ISSUE_REVIEWERS | {"meta-critic"}
_VALID_SIDES = {"new", "old"}
_VALID_DISPOSITIONS = {"still_applies", "superseded", "withdrawn"}
_VALID_VERDICTS = {"accepted", "modified", "rejected", "deferred"}


def extract_json_object(raw: str) -> str:
    """Return the JSON object at the first "{", or raw when the payload is ambiguous."""
    # Anything ambiguous stays raw so it fails to parse: a nested or smaller
    # object must not pass for the payload.
    start = raw.find("{")
    if start < 0 or raw[:start].rstrip().endswith("["):
        return raw
    decoder = json.JSONDecoder()
    try:
        end = decoder.raw_decode(raw, start)[1]
    except ValueError:
        return raw
    later = raw.find("{", end)
    while later >= 0:
        try:
            value: Any = decoder.raw_decode(raw, later)[0]
        except ValueError:
            value = None
        if isinstance(value, dict) and ("issues" in value or "curated_issues" in value):
            return raw
        later = raw.find("{", later + 1)
    return raw[start:end]


def _require_str(value: Any, field: str, ctx: str) -> None:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{ctx}.{field} must be a non-empty string, got {value!r}")


def _require_int(value: Any, field: str, ctx: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{ctx}.{field} must be an integer, got {value!r}")


def _require_enum(value: Any, field: str, ctx: str, allowed: set[str]) -> None:
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(
            f"{ctx}.{field} must be one of {sorted(allowed)}, got {value!r}"
        )


def _validate_location(location: Any, ctx: str) -> None:
    if not isinstance(location, dict):
        raise ValueError(
            f"{ctx}.location must be an object, got {type(location).__name__}"
        )
    _require_str(location.get("file"), "file", f"{ctx}.location")
    _require_enum(location.get("side"), "side", f"{ctx}.location", _VALID_SIDES)
    _require_int(location.get("start_line"), "start_line", f"{ctx}.location")
    _require_int(location.get("end_line"), "end_line", f"{ctx}.location")


def validate_reviewer_issue(payload: Any) -> None:
    """Raise ValueError if payload does not conform to output-schema.md §1."""
    if not isinstance(payload, dict):
        raise ValueError(
            f"reviewer issue payload must be an object, got {type(payload).__name__}"
        )
    data = cast(dict[str, Any], payload)

    _require_enum(data.get("reviewer"), "reviewer", "payload", _VALID_ISSUE_REVIEWERS)

    raw_issues = data.get("issues")
    if not isinstance(raw_issues, list):
        raise ValueError(
            f"payload.issues must be an array, got {type(raw_issues).__name__}"
        )
    issues = cast(list[Any], raw_issues)

    seen_source_ids: set[str] = set()
    for i, raw_issue in enumerate(issues):
        ctx = f"payload.issues[{i}]"
        if not isinstance(raw_issue, dict):
            raise ValueError(f"{ctx} must be an object, got {type(raw_issue).__name__}")
        issue = cast(dict[str, Any], raw_issue)
        _require_str(issue.get("source_issue_id"), "source_issue_id", ctx)
        source_id = issue["source_issue_id"]
        if source_id in seen_source_ids:
            raise ValueError(
                f"{ctx}.source_issue_id {source_id!r} is not unique within this payload"
            )
        seen_source_ids.add(source_id)
        _require_enum(issue.get("severity"), "severity", ctx, _VALID_SEVERITIES)
        _require_str(issue.get("title"), "title", ctx)
        _require_str(issue.get("explanation"), "explanation", ctx)
        _require_str(issue.get("suggestion"), "suggestion", ctx)
        _validate_location(issue.get("location"), ctx)

    if "prior_issue_actions" in data:
        raw_actions = data["prior_issue_actions"]
        if not isinstance(raw_actions, list):
            raise ValueError(
                "payload.prior_issue_actions must be an array, "
                f"got {type(raw_actions).__name__}"
            )
        actions = cast(list[Any], raw_actions)
        for i, raw_action in enumerate(actions):
            ctx = f"payload.prior_issue_actions[{i}]"
            if not isinstance(raw_action, dict):
                raise ValueError(
                    f"{ctx} must be an object, got {type(raw_action).__name__}"
                )
            action = cast(dict[str, Any], raw_action)
            _require_str(action.get("issue_id"), "issue_id", ctx)
            _require_enum(
                action.get("disposition"), "disposition", ctx, _VALID_DISPOSITIONS
            )
            disposition = action["disposition"]
            if disposition == "superseded":
                replacement = action.get("replacement_source_issue_id")
                _require_str(replacement, "replacement_source_issue_id", ctx)
                if replacement not in seen_source_ids:
                    raise ValueError(
                        f"{ctx}.replacement_source_issue_id {replacement!r} "
                        "does not match any source_issue_id in payload.issues[]"
                    )
            if disposition == "withdrawn":
                _require_str(action.get("justification"), "justification", ctx)


def validate_meta_critic_output(
    payload: Any, allowed_categories: set[str] | None = None
) -> None:
    """Raise ValueError if payload does not conform to output-schema.md §2.

    output-schema.md §2 says root_cause_category MUST come from
    references/reviewer-domains.md, but this module does no file I/O, so the
    caller supplies the vocabulary via allowed_categories to get that check.
    When omitted, root_cause_category is only checked for non-empty string.
    """
    if not isinstance(payload, dict):
        raise ValueError(
            f"meta-critic payload must be an object, got {type(payload).__name__}"
        )
    data = cast(dict[str, Any], payload)

    raw_curated_issues = data.get("curated_issues")
    if not isinstance(raw_curated_issues, list):
        raise ValueError(
            "payload.curated_issues must be an array, "
            f"got {type(raw_curated_issues).__name__}"
        )
    curated_issues = cast(list[Any], raw_curated_issues)

    for i, raw_issue in enumerate(curated_issues):
        ctx = f"payload.curated_issues[{i}]"
        if not isinstance(raw_issue, dict):
            raise ValueError(f"{ctx} must be an object, got {type(raw_issue).__name__}")
        issue = cast(dict[str, Any], raw_issue)
        _require_str(issue.get("root_cause_category"), "root_cause_category", ctx)
        category = issue["root_cause_category"]
        # Not _require_enum: the vocabulary is ~200 slugs, so listing them all
        # in the message would bury the offending value.
        if allowed_categories is not None and category not in allowed_categories:
            raise ValueError(
                f"{ctx}.root_cause_category {category!r} is not in the "
                "reviewer-domains.md vocabulary"
            )
        _require_enum(issue.get("severity"), "severity", ctx, _VALID_SEVERITIES)
        _require_str(issue.get("title"), "title", ctx)
        _require_str(issue.get("explanation"), "explanation", ctx)
        _require_str(issue.get("suggestion"), "suggestion", ctx)
        _validate_location(issue.get("location"), ctx)

        raw_sources = issue.get("sources")
        if not isinstance(raw_sources, list) or not raw_sources:
            raise ValueError(
                f"{ctx}.sources must be a non-empty array, got {raw_sources!r}"
            )
        sources = cast(list[Any], raw_sources)
        for j, raw_source in enumerate(sources):
            sctx = f"{ctx}.sources[{j}]"
            if not isinstance(raw_source, dict):
                raise ValueError(
                    f"{sctx} must be an object, got {type(raw_source).__name__}"
                )
            source = cast(dict[str, Any], raw_source)
            _require_enum(
                source.get("reviewer"), "reviewer", sctx, _VALID_SOURCE_REVIEWERS
            )
            _require_str(source.get("source_issue_id"), "source_issue_id", sctx)
            _require_int(source.get("round"), "round", sctx)

    _require_str(data.get("round_summary"), "round_summary", "payload")

    raw_conflicts = data.get("conflicts_resolved")
    if not isinstance(raw_conflicts, list):
        raise ValueError(
            "payload.conflicts_resolved must be an array, "
            f"got {type(raw_conflicts).__name__}"
        )
    conflicts = cast(list[Any], raw_conflicts)
    for i, raw_conflict in enumerate(conflicts):
        ctx = f"payload.conflicts_resolved[{i}]"
        if not isinstance(raw_conflict, dict):
            raise ValueError(
                f"{ctx} must be an object, got {type(raw_conflict).__name__}"
            )
        conflict = cast(dict[str, Any], raw_conflict)
        raw_conflicting_sources = conflict.get("conflicting_sources")
        if not isinstance(raw_conflicting_sources, list) or not raw_conflicting_sources:
            raise ValueError(
                f"{ctx}.conflicting_sources must be a non-empty array, "
                f"got {raw_conflicting_sources!r}"
            )
        conflicting_sources = cast(list[Any], raw_conflicting_sources)
        for j, raw_source in enumerate(conflicting_sources):
            sctx = f"{ctx}.conflicting_sources[{j}]"
            if not isinstance(raw_source, dict):
                raise ValueError(
                    f"{sctx} must be an object, got {type(raw_source).__name__}"
                )
            source = cast(dict[str, Any], raw_source)
            # Plain string, not the closed reviewer enum -- output-schema.md §2
            # documents this field as a bare string, unlike sources[].reviewer
            # above which is the closed 5-value enum; do not tighten without
            # updating the schema doc first.
            _require_str(source.get("reviewer"), "reviewer", sctx)
            _require_str(source.get("source_issue_id"), "source_issue_id", sctx)
        _require_str(conflict.get("resolution"), "resolution", ctx)


def validate_issue_verdict(payload: Any) -> None:
    """Raise ValueError if payload does not conform to output-schema.md §4."""
    if not isinstance(payload, dict):
        raise ValueError(
            f"issue verdict must be an object, got {type(payload).__name__}"
        )
    verdict = cast(dict[str, Any], payload)

    _require_str(verdict.get("issue_id"), "issue_id", "verdict")
    _require_enum(verdict.get("verdict"), "verdict", "verdict", _VALID_VERDICTS)
    outcome = verdict["verdict"]

    if outcome in ("rejected", "deferred") or "justification" in verdict:
        _require_str(verdict.get("justification"), "justification", "verdict")

    if outcome == "modified" or "implementer_notes" in verdict:
        _require_str(verdict.get("implementer_notes"), "implementer_notes", "verdict")


def validate_issue_verdicts(payload: Any) -> None:
    """Raise ValueError if payload is not a conforming array of §4 objects.

    §4 is written as a JSON array to .adversarial-review/verdicts-round-N.json
    -- this validates the whole array, prefixing each per-item error with its
    index so a caller can tell which verdict in the file is malformed.
    """
    if not isinstance(payload, list):
        raise ValueError(
            f"issue verdicts payload must be an array, got {type(payload).__name__}"
        )
    verdicts = cast(list[Any], payload)
    for i, verdict in enumerate(verdicts):
        try:
            validate_issue_verdict(verdict)
        except ValueError as exc:
            raise ValueError(f"verdicts[{i}]: {exc}") from exc
