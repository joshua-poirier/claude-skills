"""Render /ticket-pickup's terminal summary as plain text from run.json and
telemetry.summarize. Read-only and fail-soft: every missing or malformed
value renders as `unavailable`, and main() always exits 0."""

import argparse
import json
import pathlib
import re
import unicodedata
from typing import Any, cast

from telemetry import summarize
from ticket_read import label, parse_ticket

_UNAVAILABLE = "unavailable"
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_TOKEN_FIELDS = (
    ("in", "input_tokens"),
    ("out", "output_tokens"),
    ("cache-create", "cache_creation_input_tokens"),
    ("cache-read", "cache_read_input_tokens"),
)


def _dict(value: Any) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


_HIDDEN_CATEGORIES = {"Cf", "Zl", "Zp"}


def _text(value: Any) -> str:
    if not isinstance(value, str):
        return _UNAVAILABLE
    return "".join(
        c
        for c in _CONTROL_CHARS.sub("", value)
        if unicodedata.category(c) not in _HIDDEN_CATEGORIES
    )


def _int(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, int):
        return _UNAVAILABLE
    return str(value)


def _token_line(label: str, usage: Any) -> str:
    usage = _dict(usage)
    parts = " / ".join(f"{name} {_int(usage.get(key))}" for name, key in _TOKEN_FIELDS)
    return f"    {label:<14} — {parts}"


def _telemetry_block(summary: dict[str, Any] | None) -> list[str]:
    if not isinstance(summary, dict):
        return ["Telemetry: unavailable this run"]
    lines = [
        "Telemetry:",
        f"  Model calls         — {_int(summary.get('call_count'))} "
        f"({_int(summary.get('failure_count'))} failed)",
        f"  Working-set (total) — {_int(summary.get('working_set_bytes'))} bytes "
        "(ticket.md + implementation-plan.md + self-improvement.md)",
    ]
    tokens = summary.get("tokens")
    if not isinstance(tokens, dict) or tokens.get("tokens", 0) is None:
        reason = _text(_dict(tokens).get("reason"))
        lines.append(f"  Tokens: unavailable ({reason})")
        return lines
    lines.append("  Tokens:")
    lines.append(_token_line("total", tokens.get("total")))
    children = _dict(tokens.get("children"))
    if any(
        isinstance(v, int) and not isinstance(v, bool) and v > 0
        for v in children.values()
    ):
        lines.append(_token_line("controller", tokens.get("controller")))
        lines.append(_token_line("children", children))
    by_phase = _dict(tokens.get("by_phase"))
    for phase in sorted(by_phase):
        lines.append(_token_line(_text(phase), by_phase[phase]))
    if "unattributed" in tokens:
        lines.append(_token_line("unattributed", tokens["unattributed"]))
    return lines


def _warnings_block(notes: dict[str, Any], attempt: Any) -> list[str]:
    warnings = notes.get("warning")
    if not isinstance(warnings, list) or not warnings:
        return []
    current = attempt if isinstance(attempt, int) and attempt >= 1 else 1
    attempts = notes.get("warning_attempt")
    recorded = cast(list[Any], attempts) if isinstance(attempts, list) else []
    lines: list[str] = []
    for i, w in enumerate(cast(list[Any], warnings)):
        at = recorded[i] if i < len(recorded) else 1
        earlier = isinstance(at, int) and at < current
        lines.append(f"  - {_text(w)}{' (earlier attempt)' if earlier else ''}")
    return ["", "Warnings:", *lines]


def _stopped_variant(
    heading: str,
    ticket: int | str,
    phase2: str,
    phases36: str,
    notes: dict[str, Any],
    attempt: Any,
) -> list[str]:
    count = _text(notes.get("sub_issue_count"))
    return [
        heading,
        "",
        f"Ticket:  {label(ticket)} — auto-decomposed into {count} sub-issue(s)",
        "Phases:",
        "  Phase 1 — tickets read",
        phase2,
        phases36,
        *_warnings_block(notes, attempt),
    ]


def render(
    record: dict[str, Any],
    summary: dict[str, Any] | None,
    ticket: int | str,
    epic: int | str | None,
    improve_review: bool,
) -> str:
    record = _dict(record)
    notes = _dict(record.get("notes"))
    if epic is None:
        stored = record.get("epic")
        epic = (
            stored
            if isinstance(stored, (int, str)) and not isinstance(stored, bool)
            else None
        )
    epic_ref = label(epic) if epic is not None else "n/a"
    variant = notes.get("variant")

    if variant == "handed-off":
        lines = _stopped_variant(
            "Ticket pickup handed off.",
            ticket,
            "  Phase 2 — plan written, reviewed, and decomposed → handed off to "
            f"/epic-pickup --epic {ticket}",
            "  Phases 3-6 — not run by this invocation; see /epic-pickup's own "
            "terminal summary",
            notes,
            record.get("attempt"),
        )
        return "\n".join(lines) + "\n"
    if variant == "decomposed-no-handoff":
        lines = _stopped_variant(
            "Ticket pickup stopped — decomposed, not handed off.",
            ticket,
            "  Phase 2 — plan written, reviewed, and decomposed; no handoff "
            "(this run is an /epic-pickup node)",
            "  Phases 3-6 — not run by this invocation; re-plan epic "
            f"{epic_ref} to pick up the new sub-issues",
            notes,
            record.get("attempt"),
        )
        return "\n".join(lines) + "\n"
    if variant == "no-pr":
        lines = [
            "Ticket pickup complete — no tracked change, no PR.",
            "",
            f"Ticket:  {label(ticket)}",
            "Phases:",
            "  Phase 1 — tickets read",
            "  Phases 2-3 — run; the ticket needed no tracked change",
            "  Phases 4-6 — not run (no PR)",
            *_warnings_block(notes, record.get("attempt")),
        ]
        return "\n".join(lines) + "\n"

    loop = _dict(record.get("loop_review"))
    drift = _dict(record.get("scope_drift"))
    undeclared = drift.get("undeclared")

    lines: list[str] = []
    if notes.get("web_check") == "FAIL":
        lines.append('WEB CHECK FAIL — see the PR\'s "Web check" section.')
    lines += [
        "Ticket pickup complete.",
        "",
        f"Ticket:  {label(ticket)}",
        f"Epic:    {epic_ref}",
        "Plan:    .context/implementation-plan.md",
    ]
    skipped = (
        " — plan review skipped (small)"
        if (notes.get("plan_review_skipped") == "true")
        else ""
    )
    lines.append(
        f"Review profile: {_text(notes.get('profile'))} — "
        f"{_text(notes.get('rationale'))}{skipped}"
    )

    outcome = loop.get("outcome")
    if loop:
        trigger = loop.get("trigger")
        trigger_text = "none" if trigger is None else _text(trigger)
        lines.append(
            f"Loop review:    {_text(loop.get('tier'))} — {trigger_text}, "
            f"{_int(loop.get('rounds'))} round(s), {_text(outcome)}"
        )
    else:
        lines.append("Loop review:    unavailable this run")

    if isinstance(undeclared, bool) or not isinstance(undeclared, int):
        lines.append("Scope drift:    unavailable")
    elif undeclared == 0:
        lines.append("Scope drift:    none")
    else:
        lines.append(f"Scope drift:    {undeclared} undeclared file(s)")
    lines.append(f"CI: {_text(notes.get('ci'))}")
    lines.append(f"Merge state: {_text(notes.get('merge_state'))}")
    lines.append(f"PR: {_text(notes.get('pr_ready'))}")

    if not isinstance(outcome, str):
        phase5 = "outcome unavailable"
    elif outcome == "converged":
        phase5 = "no medium+ issues"
    else:
        phase5 = f"stopped: {_text(outcome)}"
    phase6 = (
        "  Phase 6 — acceptance criteria verified; acceptance test "
        f"{_text(notes.get('acceptance_test'))}; web check "
        f"{_text(notes.get('web_check'))}"
    )
    if improve_review:
        phase6 += " (+ improve-review issues filed)"
    lines += [
        "",
        "Phases:",
        "  Phase 1 — tickets read",
        "  Phase 2 — plan written and reviewed",
        "  Phase 3 — plan archived, implementation complete",
        "  Phase 4 — adversarial review",
        f"  Phase 5 — loop review ({phase5})",
        phase6,
        "",
        *_telemetry_block(summary),
    ]
    if improve_review:
        lines += [
            "",
            "Improve-review (see Phase 6 output above for issue URLs):",
            f"  Context builder          — {_text(notes.get('context_builder'))}",
            f"  Sibling 2a (review)      — {_text(notes.get('sibling_2a'))}",
            f"  Sibling 2b (plan-review) — {_text(notes.get('sibling_2b'))}",
        ]
    lines += _warnings_block(notes, record.get("attempt"))
    return "\n".join(lines) + "\n"


def _load_record(run_dir: str) -> dict[str, Any]:
    try:
        return _dict(json.loads((pathlib.Path(run_dir) / "run.json").read_text()))
    except (OSError, ValueError):
        return {}


def _ticket(value: str) -> int | str:
    return parse_ticket(value, "github" if value.isdigit() else "jira")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="summary")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--context-dir", required=True)
    parser.add_argument("--ticket", required=True, type=_ticket)
    parser.add_argument("--epic", type=_ticket, default=None)
    parser.add_argument("--improve-review", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        if exc.code == 0:
            raise
        print("Terminal summary unavailable this run")
        return 0

    try:
        try:
            summary = summarize(args.run_dir, args.context_dir)
        except Exception:  # noqa: BLE001 — telemetry must never block the summary
            summary = None
        print(
            render(
                _load_record(args.run_dir),
                summary,
                args.ticket,
                args.epic,
                args.improve_review,
            ),
            end="",
        )
    except Exception:  # noqa: BLE001 — never-crash backstop
        print("Terminal summary unavailable this run")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
