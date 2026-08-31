"""Loop-review model-tier decision logic for /ticket-pickup Phase 5.

Decides which model tier Phase 5's review loop dispatches at, and whether a
loop that failed to converge within ROUND_CAP rounds should escalate to a
higher tier. Reuses T3's risk-profile signal (classify_profile.py) as one
trigger; the other trigger is the loop itself stalling. Mirrors
classify_profile.py's shape: pure decision functions + a thin CLI, no state,
no file I/O."""

import json
from typing import Any

from classify_profile import PROFILES

DEFAULT_TIER = "sonnet"
ESCALATED_TIER = "opus"
ROUND_CAP = 5

# Elevated == every profile above the "standard" baseline. Derived from
# classify_profile.py's own PROFILES dict rather than duplicated here, so a
# future profile added there is automatically elevated here too.
#
# Deliberately includes "data-security", which has by far the widest keyword
# set in classify_profile.py ("token", "security", "permission", ...) and so
# will fire on tickets that only mention those terms in passing — epic #427's
# own text classifies as data-security on the single word "token". The round
# cap is NOT an adequate substitute here: it escalates a loop that keeps
# finding issues, but a reviewer too weak to see a security bug finds nothing
# and converges in round one, so the cap never fires. Paying for the stronger
# model up front is the safer side of that trade. The cost of the false
# positives is real though, and it is the single biggest lever on epic #427's
# "fewer non-implementation model calls" target — T7 (#434) should measure the
# initial-escalation rate rather than assume it is rare, and narrow this set
# (e.g. to architecture/cross-service only) if the data says the keyword
# breadth is dominating the numbers.
_ELEVATED_PROFILES = set(PROFILES) - {"standard"}


def initial_tier(profile: str) -> dict[str, Any]:
    """Pick the tier Phase 5's loop-review sub-agent starts at. A risk
    profile above `standard` (T3) starts directly at the escalated tier —
    review from round one is already thorough for a ticket T3 flagged as
    elevated-risk, rather than waiting for the loop to stall first.
    ROUND_CAP is not part of this return value: it's a fixed constant that
    never varies by profile, so callers reference it directly instead of
    round-tripping it through this call."""
    if profile in _ELEVATED_PROFILES:
        return {
            "tier": ESCALATED_TIER,
            "trigger": f"risk profile '{profile}' above standard",
        }
    return {"tier": DEFAULT_TIER, "trigger": None}


def decide_escalation(current_tier: str) -> dict[str, Any]:
    """Called only when the loop hits ROUND_CAP without converging. Escalates
    to the next tier if one exists; the escalated tier itself has nowhere
    higher to go, so a second cap-reached is terminal. Any current_tier value
    other than DEFAULT_TIER — including an unrecognized string — is treated
    as already-escalated/terminal: this function only ever receives a tier
    string loop_tier.py itself produced earlier in the same run, so an
    invalid value fails quiet rather than raising."""
    if current_tier == DEFAULT_TIER:
        return {
            "escalate": True,
            "tier": ESCALATED_TIER,
            "trigger": (
                f"round cap ({ROUND_CAP}) reached without convergence at {current_tier}"
            ),
        }
    return {"escalate": False, "tier": None, "trigger": None}


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="loop_tier")
    sub = parser.add_subparsers(dest="command", required=True)

    p_initial = sub.add_parser("initial-tier")
    p_initial.add_argument("--profile", required=True)

    p_escalate = sub.add_parser("escalate")
    p_escalate.add_argument("--current-tier", required=True)

    args = parser.parse_args(argv)

    try:
        if args.command == "initial-tier":
            result = initial_tier(args.profile)
        else:
            result = decide_escalation(args.current_tier)
    except Exception as exc:  # noqa: BLE001 — never-crash backstop, mirrors classify_profile.main
        outcome = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(outcome))
        return 1

    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
