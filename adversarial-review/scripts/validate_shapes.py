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
generic parse failure.
"""

from __future__ import annotations

from typing import Any, cast

_VALID_SEVERITIES = {"critical", "high", "medium", "low", "info"}
_VALID_REVIEWERS = {"generalist", "security", "architecture", "iac", "iac_ci"}
_VALID_SIDES = {"new", "old"}
_VALID_DISPOSITIONS = {"still_applies", "superseded", "withdrawn"}
_VALID_VERDICTS = {"accepted", "modified", "rejected", "deferred"}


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

    _require_enum(data.get("reviewer"), "reviewer", "payload", _VALID_REVIEWERS)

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
