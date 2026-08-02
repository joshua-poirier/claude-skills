"""Pure decision logic for the Step 6 change-size gate (SI-5).

Kept separate from run_metrics.py and the SKILL.md orchestration text so the
threshold / --allow-large / fail-open decision is independently unit-testable.
"""

from __future__ import annotations


def evaluate_gate(
    *,
    estimated_loc: int | None,
    threshold: int = 200,
    allow_large: bool,
    estimator_failed: bool = False,
) -> dict[str, bool]:
    """Decide whether Step 6 halts the run in `decompose-required`.

    `threshold` defaults to 200 — SI-5 ships it as a fixed constant with no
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
