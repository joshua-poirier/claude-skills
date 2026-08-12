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

from typing import Any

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
    if value not in allowed:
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
