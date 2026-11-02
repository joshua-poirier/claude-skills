"""Durable run-metrics record helpers (SI-0).

This file is intentionally byte-identical across the adversarial-review and
adversarial-plan-review plugins. The two plugins ship separately and cannot
share a runtime import, so the convention is shared by duplicating this file.
Keep the two copies in sync.
"""

from __future__ import annotations

import json
import pathlib
import re
from datetime import UTC, datetime
from typing import Any, cast

SCHEMA_VERSION = "1"

# Maps the plugin name to its durable, committed-by-default log directory.
# These directories are deliberately distinct from the gitignored
# ".adversarial-review/" / ".adversarial-plan-review/" working dirs.
_LOG_DIRS = {
    "adversarial-review": "adversarial-review-log",
    "adversarial-plan-review": "adversarial-plan-review-log",
}

_VALID_MODES = {"apply", "dry-run"}

_VALID_OUTCOMES = {
    "adversarial-review": {
        "converged-clean",
        "converged-with-unresolved-issues",
        "converged-with-blocked-reviewers",
        "cap-hit",
        "incomplete",
        "degraded",
        "dry-run",
    },
    "adversarial-plan-review": {
        "revised",
        "no-findings",
        "dry-run",
        "decompose-required",
        "integrity-violation",
        "skipped-small",
    },
}


def load_guidance_slugs(path: str | pathlib.Path) -> list[str]:
    """Return the slugs listed under `## Slugs` in guidance-sections.md.

    Raises ValueError if the heading is missing or lists no slugs, so a
    renamed heading or broken list fails loudly instead of yielding [].
    """
    text = pathlib.Path(path).read_text(encoding="utf-8")
    _, sep, body = text.partition("\n## Slugs\n")
    slugs = re.findall(r"(?m)^- `([a-z0-9]+(?:-[a-z0-9]+)*)`$", body)
    if not sep or not slugs:
        raise ValueError(f"no slugs found under '## Slugs' in {path}")
    return slugs


def count_guidance_sections(
    entries: list[dict[str, Any]], known_slugs: list[str]
) -> dict[str, int]:
    """Histogram ledger entries by their guidance_section tag.

    Entries without the field are skipped. A value that is not a string in
    known_slugs or "general" counts under "unknown", so the histogram can
    never grow stray keys or fail validation.
    """
    known = {*known_slugs, "general"}
    counts: dict[str, int] = {}
    for entry in entries:
        if "guidance_section" not in entry:
            continue
        value = entry["guidance_section"]
        key = value if isinstance(value, str) and value in known else "unknown"
        counts[key] = counts.get(key, 0) + 1
    return counts


def _utc_now_iso() -> str:
    """Return the current UTC time as ISO-8601 with a trailing Z."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_record(
    *,
    run_id: str,
    plugin: str,
    mode: str,
    outcome: str,
    detail: dict[str, Any],
    ts: str | None = None,
    tokens: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble a run-metrics record envelope.

    Stamps schema_version, ts (UTC now when unset), and reserves tokens as
    None by default for a future SI to backfill.
    """
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "ts": ts if ts is not None else _utc_now_iso(),
        "plugin": plugin,
        "mode": mode,
        "outcome": outcome,
        "tokens": tokens,
        "detail": detail,
    }


_REQUIRED_ENVELOPE_KEYS = (
    "schema_version",
    "run_id",
    "ts",
    "plugin",
    "mode",
    "outcome",
    "tokens",
    "detail",
)


def validate_record(record: dict[str, Any]) -> None:
    """Raise ValueError if the record does not conform to the SI-0 schema.

    Checks: required envelope keys present, schema_version matches, plugin and
    mode are known, outcome is valid for the plugin, and detail is a dict.
    Intentionally shallow on detail contents — the controllers own detail
    assembly and the schema doc is the human contract for the block shape.
    """
    for key in _REQUIRED_ENVELOPE_KEYS:
        if key not in record:
            raise ValueError(f"run-metrics record missing required key: {key}")

    if record["schema_version"] != SCHEMA_VERSION:
        raise ValueError(
            f"run-metrics record schema_version must be {SCHEMA_VERSION!r}, "
            f"got {record['schema_version']!r}"
        )

    plugin = record["plugin"]
    if not isinstance(plugin, str):
        raise ValueError(
            f"run-metrics record plugin must be a string, got {type(plugin).__name__}"
        )
    if plugin not in _LOG_DIRS:
        raise ValueError(f"run-metrics record unknown plugin: {plugin!r}")

    mode = record["mode"]
    if not isinstance(mode, str):
        raise ValueError(
            f"run-metrics record mode must be a string, got {type(mode).__name__}"
        )
    if mode not in _VALID_MODES:
        raise ValueError(
            f"run-metrics record mode must be one of {sorted(_VALID_MODES)}, "
            f"got {mode!r}"
        )

    outcome = record["outcome"]
    if not isinstance(outcome, str):
        raise ValueError(
            f"run-metrics record outcome must be a string, got {type(outcome).__name__}"
        )
    if outcome not in _VALID_OUTCOMES[plugin]:
        raise ValueError(
            f"run-metrics record outcome {outcome!r} is not valid for plugin {plugin!r}"
        )

    ts = record["ts"]
    try:
        datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, TypeError):
        raise ValueError(
            f"run-metrics record ts must be ISO-8601 UTC (YYYY-MM-DDTHH:MM:SSZ), "
            f"got {ts!r}"
        ) from None

    if not isinstance(record["detail"], dict):
        raise ValueError("run-metrics record detail must be an object")
    if "verdict_detail" in record["detail"] and not isinstance(
        record["detail"]["verdict_detail"], list
    ):
        raise ValueError("run-metrics record detail.verdict_detail must be a list")

    detail = cast(dict[str, Any], record["detail"])
    sections = detail.get("guidance_sections")
    if "guidance_sections" in detail and not (
        isinstance(sections, dict)
        and all(
            isinstance(k, str)
            and k
            and isinstance(v, int)
            and not isinstance(v, bool)
            and v >= 0
            for k, v in cast(dict[Any, Any], sections).items()
        )
    ):
        raise ValueError(
            "run-metrics record detail.guidance_sections must map non-empty "
            "slugs to non-negative integers"
        )

    tokens = record["tokens"]
    if tokens is not None and not isinstance(tokens, dict):
        raise ValueError("run-metrics record tokens must be an object or null")

    run_id = record["run_id"]
    if not isinstance(run_id, str):
        raise ValueError(
            f"run-metrics record run_id must be a string, got {type(run_id).__name__}"
        )
    if not re.fullmatch(r"[A-Za-z0-9_\-]+", run_id):
        raise ValueError(
            f"run-metrics record run_id must contain only alphanumeric characters, "
            f"underscores, and hyphens, got {run_id!r}"
        )


def write_record(record: dict[str, Any], *, root: str = ".") -> str:
    """Validate the record, then write it to <root>/<plugin>-log/<run_id>.json.

    Creates the log directory if needed. Returns the written path. One file
    per run keeps writes conflict-free across worktrees and developers.

    Raises ValueError if a file for this run_id already exists, so the best-
    effort wrapper surfaces a warning rather than silently overwriting a prior
    run's durable record (two runs sharing the same second-granularity run_id
    would otherwise collide silently).
    """
    validate_record(record)
    log_dir = pathlib.Path(root) / _LOG_DIRS[record["plugin"]]
    log_dir.mkdir(parents=True, exist_ok=True)
    out_path = log_dir / f"{record['run_id']}.json"
    try:
        with out_path.open("x", encoding="utf-8") as fh:
            fh.write(json.dumps(record, indent=2) + "\n")
    except FileExistsError:
        raise ValueError(f"run-metrics file already exists: {out_path}") from None
    return str(out_path)
