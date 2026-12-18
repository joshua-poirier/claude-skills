"""Loop-review model-tier decision logic for /ticket-pickup Phase 5.

Decides which model tier Phase 5's review loop dispatches at, and whether a
loop that failed to converge within ROUND_CAP rounds should escalate to a
higher tier. Reuses T3's risk-profile signal (classify_profile.py) as one
trigger; the other trigger is the loop itself stalling. Mirrors
classify_profile.py's shape: pure decision functions + a thin CLI.
`start`/`report` own Phase 5's run.json bookkeeping; the decision functions
stay pure."""

import json
from typing import Any

from classify_profile import PROFILES, classify

DEFAULT_TIER = "sonnet"
ESCALATED_TIER = "opus"
ROUND_CAP = 5
PROFILE_FAILSAFE_TRIGGER = (
    "FAILSAFE: Phase 2 profile unavailable and not recoverable from "
    ".context/ticket.md — failing safe to full tier"
)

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


def _stored_rounds(record: dict[str, Any]) -> int:
    value = record.get("loop_rounds", 0)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _set_rounds(run_dir: str, total: int) -> None:
    import run_state  # circular: run_state imports loop_tier at module top

    record = run_state._read_run(run_dir)
    record["loop_rounds"] = total
    run_state._write_run(run_dir, record)


def start(
    run_dir: str,
    ticket_file: str,
    profile: str | None = None,
    full_review: bool = False,
) -> dict[str, Any]:
    import run_state  # circular: run_state imports loop_tier at module top

    prior: dict[str, Any] = run_state._read_run(run_dir).get("loop_review") or {}
    if prior.get("outcome") == "cap-reached" and prior.get("tier") == ESCALATED_TIER:
        run_state.update_phase(run_dir, "phase5", "failure")
        return {
            "action": "skip",
            "tier": prior["tier"],
            "rounds": prior.get("rounds"),
            "trigger": prior.get("trigger"),
            "outcome": "cap-reached",
        }

    rationale: str | None = None
    if profile is not None:
        decision = initial_tier(profile)
    else:
        try:
            with open(ticket_file, encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError):
            profile = None
            decision = {"tier": ESCALATED_TIER, "trigger": PROFILE_FAILSAFE_TRIGGER}
        else:
            classified = classify(text, full_review=full_review)
            profile = str(classified["profile"])
            rationale = classified["rationale"]
            decision = initial_tier(profile)

    _set_rounds(run_dir, 0)
    run_state.update_phase(run_dir, "phase5", "started")
    return {
        "action": "dispatch",
        "tier": decision["tier"],
        "trigger": decision["trigger"],
        "round_cap": ROUND_CAP,
        "profile": profile,
        "rationale": rationale,
    }


def report(
    run_dir: str,
    tier: str,
    outcome: str,
    rounds: str | int,
    trigger: str | None = None,
    open_blocking: int | None = None,
) -> dict[str, Any]:
    import run_state  # circular: run_state imports loop_tier at module top

    if tier not in (DEFAULT_TIER, ESCALATED_TIER):
        raise ValueError(f"unknown tier {tier!r}")
    try:
        clamped = max(0, min(ROUND_CAP, int(rounds)))
    except Exception:  # noqa: BLE001 — any unparseable count is 0
        clamped = 0
    escalation = decide_escalation(tier)
    escalate = outcome == "cap-reached" and escalation["escalate"]
    final = outcome if outcome in ("converged", "cap-reached") else "aborted"

    # run.json bookkeeping must never change the loop's decision.
    error: str | None = None
    try:
        total = _stored_rounds(run_state._read_run(run_dir)) + clamped
    except Exception as exc:  # noqa: BLE001
        total, error = clamped, f"{type(exc).__name__}: {exc}"
    else:
        try:
            if not escalate:
                run_state.record_loop_decision(
                    run_dir, tier, trigger, total, final, open_blocking
                )
                run_state.update_phase(
                    run_dir, "phase5", "success" if final == "converged" else "failure"
                )
            _set_rounds(run_dir, total)
        except Exception as exc:  # noqa: BLE001
            error = f"{type(exc).__name__}: {exc}"

    if escalate:
        result: dict[str, Any] = {
            "action": "dispatch",
            "tier": ESCALATED_TIER,
            "trigger": escalation["trigger"],
            "round_cap": ROUND_CAP,
        }
    else:
        result = {
            "action": "stop",
            "outcome": final,
            "tier": tier,
            "rounds": total,
            "trigger": trigger,
            "no_report": outcome == "no-report",
        }
    if error:
        result["error"] = error
    return result


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="loop_tier")
    sub = parser.add_subparsers(dest="command", required=True)

    p_initial = sub.add_parser("initial-tier")
    p_initial.add_argument("--profile", required=True)

    p_escalate = sub.add_parser("escalate")
    p_escalate.add_argument("--current-tier", required=True)

    p_start = sub.add_parser("start")
    p_start.add_argument("--run-dir", required=True)
    p_start.add_argument("--ticket-file", required=True)
    p_start.add_argument("--profile")
    p_start.add_argument("--full-review", action="store_true")

    p_report = sub.add_parser("report")
    p_report.add_argument("--run-dir", required=True)
    p_report.add_argument("--tier", required=True)
    p_report.add_argument("--outcome", required=True)
    p_report.add_argument("--rounds", default="0")
    p_report.add_argument("--trigger")

    args = parser.parse_args(argv)

    if args.command == "start":
        try:
            result = start(
                args.run_dir, args.ticket_file, args.profile, args.full_review
            )
        except Exception as exc:  # noqa: BLE001 — fail safe to the full tier
            try:
                import run_state

                _set_rounds(args.run_dir, 0)
                run_state.update_phase(args.run_dir, "phase5", "started")
            except Exception:  # noqa: BLE001, S110 — best-effort bookkeeping  # nosec B110
                pass
            result = {
                "action": "dispatch",
                "tier": ESCALATED_TIER,
                "trigger": (
                    f"FAILSAFE: loop_tier start failed ({type(exc).__name__})"
                    " — failing safe to full tier"
                ),
                "round_cap": ROUND_CAP,
                "profile": None,
                "rationale": None,
                "error": f"{type(exc).__name__}: {exc}",
            }
        print(json.dumps(result))
        return 0

    if args.command == "report":
        try:
            result = report(
                args.run_dir, args.tier, args.outcome, args.rounds, args.trigger
            )
        except Exception as exc:  # noqa: BLE001 — never block the caller
            result = {
                "action": "stop",
                "outcome": "aborted",
                "tier": args.tier,
                "rounds": 0,
                "trigger": args.trigger,
                "no_report": args.outcome == "no-report",
                "error": f"{type(exc).__name__}: {exc}",
            }
        print(json.dumps(result))
        return 0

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
