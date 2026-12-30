"""Minimal resume-state store for /epic-pickup: records the linearized
ticket order for one epic run and which nodes have completed (with each
node's resulting branch and PR URL), so re-invoking /epic-pickup for the
same epic after a halt continues from the first incomplete node instead
of restarting the whole stack. Deliberately much smaller than
ticket-pickup/scripts/run_state.py — this needs one flat JSON blob per
epic, not a schema-versioned multi-phase artifact; each node's own
/ticket-pickup run already has its own full run-state record."""

import json
import os
import pathlib
from typing import Any


def state_path(context_dir: str, epic: int) -> pathlib.Path:
    return pathlib.Path(context_dir) / "epic-pickup" / f"epic-{epic}.json"


def load(context_dir: str, epic: int) -> dict[str, Any] | None:
    path = state_path(context_dir, epic)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"corrupt epic-pickup state for epic #{epic} at {path}: {exc}"
        ) from exc


def save(context_dir: str, epic: int, state: dict[str, Any]) -> None:
    """Atomic write — same pattern as run_state.py's _write_run: write to a
    sibling temp file, then os.replace() onto the real path, so a crash
    mid-write never leaves a truncated/corrupt state file.

    ponytail: if write_text() itself fails (e.g. disk full), the partial
    .json.tmp is left on disk uncleaned — the next save() overwrites it, so
    it's self-healing, not an unbounded leak. Add explicit cleanup only if
    an out-of-band process ever needs to distinguish stale tmp files."""
    path = state_path(context_dir, epic)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(state, indent=2) + "\n")
    os.replace(tmp_path, path)


def init(context_dir: str, epic: int, order: list[int]) -> dict[str, Any]:
    if load(context_dir, epic) is not None:
        raise RuntimeError(
            f"epic-pickup state for epic #{epic} already exists — delete "
            f"{state_path(context_dir, epic)} to restart from scratch"
        )
    state: dict[str, Any] = {"epic": epic, "order": order, "completed": {}}
    save(context_dir, epic, state)
    return state


def mark_complete(
    context_dir: str,
    epic: int,
    ticket: int,
    branch: str,
    pr_url: str,
    size: dict[str, int] | None = None,
) -> dict[str, Any]:
    # ponytail: read-modify-write, single-writer assumed (one /epic-pickup
    # run per epic at a time); two concurrent invocations for the same epic
    # can silently lose one node's completion. Upgrade: a lockfile in
    # save() if concurrent runs against the same epic ever become real.
    state = load(context_dir, epic)
    if state is None:
        raise RuntimeError(f"no epic-pickup state for epic #{epic} — call init first")
    if ticket not in state["order"]:
        raise ValueError(
            f"ticket #{ticket} is not in epic #{epic}'s order {state['order']}"
        )
    entry: dict[str, Any] = {"branch": branch, "pr_url": pr_url}
    if size:
        entry["size"] = size
    state["completed"][str(ticket)] = entry
    save(context_dir, epic, state)
    return state


def replace_node(
    context_dir: str,
    epic: int,
    ticket: int,
    subs: list[int],
    estimate: dict[str, int] | None = None,
) -> dict[str, Any]:
    # ponytail: single-writer like mark_complete; a lock if runs ever overlap.
    state = load(context_dir, epic)
    if state is None:
        raise RuntimeError(f"no epic-pickup state for epic #{epic} — call init first")
    order = state["order"]
    if state.get("splits", {}).get(str(ticket)) == subs:
        return state
    if ticket not in order or str(ticket) in state["completed"]:
        raise ValueError(f"ticket #{ticket} is not a pending node of epic #{epic}")
    known = set(order) | {int(k) for k in state.get("splits", {})}
    if not subs or len(set(subs)) != len(subs) or set(subs) & known:
        raise ValueError(
            f"sub-issues {subs} are empty, repeated, or already known to epic #{epic}"
        )
    i = order.index(ticket)
    order[i : i + 1] = subs
    state.setdefault("splits", {})[str(ticket)] = list(subs)
    if estimate is not None:
        state.setdefault("split_estimates", {})[str(ticket)] = estimate
    save(context_dir, epic, state)
    return state


def next_node(state: dict[str, Any]) -> int | None:
    """First ticket in `order` not yet present in `completed`, or None
    when every node has completed."""
    for ticket in state["order"]:
        if str(ticket) not in state["completed"]:
            return ticket
    return None


def resume_base(state: dict[str, Any], ticket: int) -> str:
    """The branch the given ticket should be checked out against before
    invoking /ticket-pickup: the previous node's recorded branch, or
    "main" for the first node in `order`."""
    order = state["order"]
    idx = order.index(ticket)
    if idx == 0:
        return "main"
    prev_ticket = order[idx - 1]
    if str(prev_ticket) not in state["completed"]:
        raise ValueError(
            f"ticket #{ticket} cannot be resumed until "
            f"ticket #{prev_ticket} is completed"
        )
    return state["completed"][str(prev_ticket)]["branch"]


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="epic_state")
    parser.add_argument("--context-dir", default=".context")
    parser.add_argument("--epic", required=True, type=int)
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("--order", required=True, help="comma-separated ticket numbers")

    sub.add_parser("load")

    p_complete = sub.add_parser("mark-complete")
    p_complete.add_argument("--ticket", required=True, type=int)
    p_complete.add_argument("--branch", required=True)
    p_complete.add_argument("--pr-url", required=True)

    sub.add_parser("next-node")
    sub.add_parser("resume-base")

    args = parser.parse_args(argv)

    try:
        if args.command == "init":
            order = [int(t) for t in args.order.split(",") if t.strip()]
            print(json.dumps(init(args.context_dir, args.epic, order)))
            return 0

        state = load(args.context_dir, args.epic)
        if args.command == "load":
            print(json.dumps(state))
            return 0 if state is not None else 1

        if state is None:
            print(json.dumps({"error": f"no epic-pickup state for epic #{args.epic}"}))
            return 1

        if args.command == "mark-complete":
            print(
                json.dumps(
                    mark_complete(
                        args.context_dir,
                        args.epic,
                        args.ticket,
                        args.branch,
                        args.pr_url,
                    )
                )
            )
            return 0
        if args.command == "next-node":
            node = next_node(state)
            print(json.dumps({"next_node": node}))
            return 0
        if args.command == "resume-base":
            node = next_node(state)
            if node is None:
                print(json.dumps({"error": "all nodes already complete"}))
                return 1
            print(json.dumps({"ticket": node, "base": resume_base(state, node)}))
            return 0
        return 1
    except Exception as exc:  # noqa: BLE001 — never-crash backstop, mirrors run_state.main
        print(json.dumps({"error": str(exc)}))
        return 1


if __name__ == "__main__":
    import sys

    sys.exit(main())
