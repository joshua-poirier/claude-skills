"""Read-side aggregation of SI-0 run-metrics logs into a baseline report (SI-1)."""

from __future__ import annotations

import json
import pathlib
import sys
from typing import Any

from run_metrics import validate_record

_LOG_DIR_NAMES = {
    "adversarial-review": "adversarial-review-log",
    "adversarial-plan-review": "adversarial-plan-review-log",
}


def discover_records(
    roots: list[str],
) -> tuple[dict[str, dict[str, dict[str, Any]]], list[str]]:
    """Load run-metrics records from every <root>/<plugin>-log/*.json.

    Dedupes by run_id within each plugin across all roots, keeping the first
    occurrence (roots are scanned in the order given). Malformed files
    (including valid-JSON-but-non-object files), files whose plugin field
    doesn't match the directory they were found in, and same-run_id records
    whose content diverges across roots (ignoring `ts`, since two otherwise-
    identical records legitimately get different write timestamps) are all
    skipped/resolved-by-first-seen with a warning — printed to stderr and
    also returned, so callers can surface data-quality issues in a generated
    report rather than only in the terminal.
    """
    by_plugin: dict[str, dict[str, dict[str, Any]]] = {
        plugin: {} for plugin in _LOG_DIR_NAMES
    }
    warnings: list[str] = []

    def _warn(message: str) -> None:
        print(f"warning: {message}", file=sys.stderr)
        warnings.append(message)

    for root in roots:
        for plugin, dir_name in _LOG_DIR_NAMES.items():
            log_dir = pathlib.Path(root) / dir_name
            if not log_dir.is_dir():
                continue
            for path in sorted(log_dir.glob("*.json")):
                try:
                    record = json.loads(path.read_text())
                    validate_record(record)
                except (json.JSONDecodeError, ValueError, TypeError) as exc:
                    # TypeError covers valid-JSON-but-non-object files (e.g. a bare
                    # `42` or `null`), which validate_record's `key not in record`
                    # check otherwise raises uncaught, aborting the whole scan.
                    _warn(f"skipping malformed record {path}: {exc}")
                    continue
                if record["plugin"] != plugin:
                    _warn(
                        f"skipping {path}: plugin field {record['plugin']!r} "
                        f"does not match its directory ({dir_name})"
                    )
                    continue
                run_id = record["run_id"]
                existing = by_plugin[plugin].get(run_id)
                if existing is None:
                    by_plugin[plugin][run_id] = record
                elif {k: v for k, v in existing.items() if k != "ts"} != {
                    k: v for k, v in record.items() if k != "ts"
                }:
                    _warn(
                        f"run_id {run_id!r} ({plugin}) has diverging content "
                        f"across roots (ignoring ts); keeping the first one "
                        f"found and ignoring {path}"
                    )
    return by_plugin, warnings
