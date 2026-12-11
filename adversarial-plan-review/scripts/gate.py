"""Step 6 change-size gate (SI-5): decision logic and the CLI that writes gate.json.

Kept separate from run_metrics.py and the SKILL.md orchestration text so the
threshold / --allow-large / fail-open decision is independently unit-testable.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import TypeGuard

THRESHOLD = 300


def evaluate_gate(
    *,
    estimated_loc: int | None,
    threshold: int = THRESHOLD,
    allow_large: bool,
    estimator_failed: bool = False,
) -> dict[str, bool]:
    """Decide whether Step 6 halts the run in `decompose-required`.

    `threshold` defaults to 300 — SI-5 ships it as a fixed constant with no
    user-facing flag, so this default is its single source of truth. The
    parameter stays overridable for tests and for a future --loc-threshold.

    Fail-open: when the estimator failed there is no estimate to gate on, so
    the run always proceeds ungated regardless of `allow_large`.
    """
    if estimator_failed:
        return {"gated": False, "overridden": False}

    would_gate = estimated_loc is not None and estimated_loc >= threshold
    return {
        "gated": would_gate and not allow_large,
        "overridden": would_gate and allow_large,
    }


def evaluate_skip(
    *,
    estimated_loc: int | None,
    skip_below: int | None,
    gated: bool,
    allow_large: bool,
) -> bool:
    """Decide whether Step 6 skips the review as `skipped-small`.

    Fails toward reviewing: no usable estimate (None on estimator failure, or
    <= 0 for a degenerate result), a gated plan, an explicit --allow-large, or
    no --skip-below all mean "do not skip".
    """
    if gated or allow_large or skip_below is None:
        return False
    if estimated_loc is None or estimated_loc <= 0:
        return False
    return estimated_loc < skip_below


def _is_int(v: object) -> TypeGuard[int]:
    return isinstance(v, int) and not isinstance(v, bool)


def _reject(reason: str) -> None:
    print(f"gate: invalid estimate: {reason}", file=sys.stderr)
    return None


def load_estimate(path: str) -> dict | None:
    try:
        text = Path(path).read_text(encoding="utf-8").strip()
        fenced = re.search(
            r"^```[^\n]*\n(.*?)\n```[ \t]*$", text, re.DOTALL | re.MULTILINE
        )
        if fenced:
            text = fenced.group(1)
        data = json.loads(text)
    except (OSError, ValueError) as exc:
        return _reject(f"cannot read {path}: {exc}")
    if not isinstance(data, dict):
        return _reject("top level is not an object")
    total, tasks = data.get("estimated_loc_total"), data.get("tasks")
    if not _is_int(total) or total < 0:
        return _reject("estimated_loc_total is not a non-negative int")
    if not isinstance(tasks, list):
        return _reject("tasks is not a list")
    for t in tasks:
        if not (
            isinstance(t, dict)
            and isinstance(t.get("task"), str)
            and _is_int(t.get("estimated_loc"))
            and t["estimated_loc"] >= 0
            and isinstance(t.get("files"), list)
            and all(isinstance(f, str) for f in t["files"])
        ):
            return _reject(f"malformed task entry: {t!r}")
    summed = sum(t["estimated_loc"] for t in tasks)
    if summed != total:
        return _reject(f"estimated_loc_total {total} != sum of tasks {summed}")
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--estimate-file", required=True)
    ap.add_argument("--allow-large", required=True, choices=["true", "false"])
    ap.add_argument("--skip-below", type=int, default=None)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    estimate = load_estimate(args.estimate_file)
    if estimate is None:
        result = {
            "estimator_failed": True,
            "gated": False,
            "overridden": False,
            "skipped": False,
            "threshold": THRESHOLD,
            "estimated_loc_total": None,
            "tasks": [],
        }
    else:
        total = estimate["estimated_loc_total"]
        allow_large = args.allow_large == "true"
        gate = evaluate_gate(estimated_loc=total, allow_large=allow_large)
        result = {
            "estimator_failed": False,
            **gate,
            "skipped": evaluate_skip(
                estimated_loc=total,
                skip_below=args.skip_below,
                gated=gate["gated"],
                allow_large=allow_large,
            ),
            "threshold": THRESHOLD,
            "estimated_loc_total": total,
            "tasks": sorted(
                estimate["tasks"], key=lambda t: t["estimated_loc"], reverse=True
            ),
        }

    line = json.dumps(result)
    try:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(line)
    except OSError as exc:
        print(f"gate: could not write {args.out}: {exc}", file=sys.stderr)
    print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
