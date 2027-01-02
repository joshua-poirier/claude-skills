"""Versioned run-state contract for /ticket-pickup: one run.json per run
directory recording source, ticket/epic, base SHA, per-phase status, and
artifact hashes. Like telemetry.py, this schema stores only identifiers and
hashes — never file content — plus short, length-capped note strings for the
terminal summary. Note values that come from sub-agents or tool output go in
through `record-note --value-file`, never argv."""

import hashlib
import json
import os
import pathlib
from typing import Any

from loop_tier import DEFAULT_TIER, ESCALATED_TIER
from ticket_read import parse_ticket

SCHEMA_VERSION = 1
_RUN_JSON_FILENAME = "run.json"
_VALID_PHASE_STATUSES = {"success", "failure", "started"}


def _run_json_path(run_dir: str) -> pathlib.Path:
    return pathlib.Path(run_dir) / _RUN_JSON_FILENAME


def _read_run(run_dir: str) -> dict[str, Any]:
    return json.loads(_run_json_path(run_dir).read_text())


def _attempt(record: dict[str, Any]) -> int:
    attempt = record.get("attempt")
    return attempt if isinstance(attempt, int) and attempt >= 1 else 1


def _write_run(run_dir: str, record: dict[str, Any]) -> None:
    """Write run.json atomically: a crash mid-write must never leave a
    truncated/corrupt file, since that would silently disable run-state
    tracking for the rest of the run (JSONDecodeError on the next read) and
    lose resumability for exactly the crash scenario resumability exists to
    handle. Write to a sibling temp file, then os.replace() onto the real
    path — os.replace is atomic on both POSIX and Windows."""
    path = pathlib.Path(run_dir)
    path.mkdir(parents=True, exist_ok=True)
    final_path = path / _RUN_JSON_FILENAME
    tmp_path = path / f"{_RUN_JSON_FILENAME}.tmp"
    tmp_path.write_text(json.dumps(record))
    os.replace(tmp_path, final_path)


def init_run(
    run_dir: str,
    source: str,
    ticket: int | str,
    epic: int | str | None,
    base_sha: str,
    github_repo: str | None = None,
    pr_base: str | None = None,
    flags: list[str] | None = None,
    ticket_source: str = "github",
) -> dict[str, Any]:
    """Write a fresh run.json. Only called once per run directory — RUN_ID
    already embeds a timestamp + PID, so a fresh run never collides with an
    existing one; callers resuming a prior run use update_phase /
    record_artifact_hash instead of calling this again."""
    record: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "source": source,
        "ticket": ticket,
        "epic": epic,
        "base_sha": base_sha,
        "github_repo": github_repo,
        "pr_base": pr_base,
        "flags": flags or [],
        "attempt": 1,
        "phase_state": {},
        "artifact_hashes": {},
    }
    if ticket_source != "github":
        record["ticket_source"] = ticket_source
    _write_run(run_dir, record)
    return record


def _runner_alive(record: dict[str, Any]) -> bool:
    runner: dict[str, Any] = record.get("runner") or {}
    pid = runner.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def resume_run(
    run_dir: str, pr_base: str | None, flags: list[str] | None
) -> dict[str, Any]:
    """Start a new attempt on a resumed run: bump `attempt`, overwrite `pr_base`
    and `flags` with this invocation's values, and return the record plus a
    `report` line naming what changed (None when nothing did). A run.json
    written before `attempt` existed counts as attempt 1."""
    record = _read_run(run_dir)
    if _runner_alive(record):
        raise RuntimeError("runner-active")
    record["attempt"] = _attempt(record) + 1
    new_flags = flags or []
    changes: list[str] = []
    if pr_base is not None and pr_base != record.get("pr_base"):
        changes.append(f"pr_base {record.get('pr_base')!r} -> {pr_base!r}")
        record["pr_base"] = pr_base
    old_flags: list[str] = record.get("flags") or []
    if set(new_flags) != set(old_flags):
        added = sorted(set(new_flags) - set(old_flags))
        removed = sorted(set(old_flags) - set(new_flags))
        changes.append(
            "flags " + " ".join([f"+{f}" for f in added] + [f"-{f}" for f in removed])
        )
        record["flags"] = new_flags
    state = record["phase_state"]
    # A clean Phase 5 abort writes `failure` and the run continues into Phase 6,
    # so current_phase would skip straight past Phase 5 on resume.
    if state.get("phase5") == "failure":
        state["phase5"] = "started"
        state.pop("phase6", None)
        runner: dict[str, Any] = record.get("runner") or {}
        runner.pop("loop", None)
        runner.pop("copilot", None)
        steps: dict[str, Any] = runner.get("steps") or {}
        runner["steps"] = {
            k: v for k, v in steps.items() if k in ("archive", "scope_drift")
        }
    _write_run(run_dir, record)
    report = f"Resume: {'; '.join(changes)} (using the new values)" if changes else None
    return {**record, "report": report}


def update_phase(run_dir: str, phase: str, status: str) -> dict[str, Any]:
    """Record one phase's status in run.json's phase_state map. `status` is
    telemetry.py's success/failure vocabulary (no `timeout` — no phase in
    this ticket's scope produces one) plus `started`: a phase writes
    `started` immediately before dispatching its sub-agent and overwrites it
    with success/failure on a clean return. This makes `started` (never
    overwritten) the signal that the phase was dispatched but the process
    died before it could report a terminal outcome — see Task 9, where
    phase5's `started` marker is what makes a hard abort (crash,
    context-limit, user interruption) resumable, not just a clean failure
    the sub-agent itself reported before returning."""
    if status not in _VALID_PHASE_STATUSES:
        raise ValueError(
            f"status must be one of {sorted(_VALID_PHASE_STATUSES)}, got {status!r}"
        )
    record = _read_run(run_dir)
    record["phase_state"][phase] = status
    _write_run(run_dir, record)
    return record


def update_base_sha(run_dir: str, base_sha: str) -> dict[str, Any]:
    """Overwrite run.json's base_sha. Phase 3 (implementation commit+push)
    and Phase 4 always run before Phase 5, so by the time Phase 5 starts,
    HEAD has already moved past the base_sha init_run captured back in Step
    3 — comparing a future find-resumable call's freshly-computed HEAD
    against that stale value would (almost) never match. Called right
    before Phase 5 dispatches, with a freshly recomputed base_sha, so the
    stored value instead reflects "the git state Phase 5 started from":
    a later find-resumable comparison then only fails on drift that
    happened *after* the abort (e.g. a manual rebase/reset/checkout), which
    is exactly the drift it's meant to guard against."""
    record = _read_run(run_dir)
    record["base_sha"] = base_sha
    _write_run(run_dir, record)
    return record


def _hash_file(path: str) -> str:
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def record_artifact_hash(run_dir: str, name: str, path: str) -> dict[str, Any]:
    """Hash the artifact's *current* on-disk bytes and store it under
    artifact_hashes[name]. Takes a path rather than content so no artifact
    text (which may carry ticket/PR content) is ever passed through this
    function's arguments or return value — only its digest."""
    digest = _hash_file(path)
    record = _read_run(run_dir)
    record["artifact_hashes"][name] = digest
    _write_run(run_dir, record)
    return record


_VALID_LOOP_OUTCOMES = {"converged", "aborted", "cap-reached"}
_VALID_LOOP_TIERS = {DEFAULT_TIER, ESCALATED_TIER}


def record_loop_decision(
    run_dir: str,
    tier: str,
    trigger: str | None,
    rounds: int,
    outcome: str,
    open_blocking: int | None = None,
) -> dict[str, Any]:
    """Record Phase 5's final loop-review tier decision under the
    `loop_review` key: which tier the loop ultimately ran at, why (None if it
    never left the default tier), how many rounds ran in total across
    attempts, and how it ended. Called once, after Phase 5's (possibly
    escalated) dispatch returns a terminal report — not per attempt."""
    if outcome not in _VALID_LOOP_OUTCOMES:
        raise ValueError(
            f"outcome must be one of {sorted(_VALID_LOOP_OUTCOMES)}, got {outcome!r}"
        )
    if tier not in _VALID_LOOP_TIERS:
        raise ValueError(
            f"tier must be one of {sorted(_VALID_LOOP_TIERS)}, got {tier!r}"
        )
    record = _read_run(run_dir)
    record["loop_review"] = {
        "tier": tier,
        "trigger": trigger,
        "rounds": rounds,
        "outcome": outcome,
    }
    if open_blocking is not None:
        record["loop_review"]["open_blocking"] = open_blocking
    _write_run(run_dir, record)
    return record


def record_scope_drift(run_dir: str, undeclared: int) -> dict[str, Any]:
    """Record the count of files changed outside the plan's declared set under
    `scope_drift`. A separate key from `phase_state`, so /epic-pickup's read of
    phase_state.phase6 is unaffected."""
    record = _read_run(run_dir)
    record["scope_drift"] = {"undeclared": undeclared}
    _write_run(run_dir, record)
    return record


def record_plan_lint(run_dir: str, findings: int) -> dict[str, Any]:
    """Record Phase 2 step 5.0's remaining plan-structure finding count under
    the top-level `plan_lint` key. Never touches `phase_state` — /epic-pickup
    reads phase_state.phase6 as its node-success gate. A re-run overwrites."""
    if findings < 0:
        raise ValueError(f"findings must be >= 0, got {findings}")
    record = _read_run(run_dir)
    record["plan_lint"] = {"findings": findings}
    _write_run(run_dir, record)
    return record


def record_acceptance(run_dir: str, met: int, verified_met: int) -> dict[str, Any]:
    """Record Phase 6's probe-verified acceptance counts under `acceptance`.
    Never touches phase_state: /epic-pickup keeps reading phase6 as its
    node-success gate, which still means only "the report was returned"."""
    if not 0 <= verified_met <= met:
        raise ValueError(
            f"verified_met must be within 0..met, got {verified_met} of {met}"
        )
    record = _read_run(run_dir)
    record["acceptance"] = {"met": met, "verified_met": verified_met}
    _write_run(run_dir, record)
    return record


NOTE_KEYS = frozenset(
    {
        "profile",
        "rationale",
        "plan_review_skipped",
        "acceptance_test",
        "web_check",
        "ci",
        "merge_state",
        "pr_ready",
        "context_builder",
        "sibling_2a",
        "sibling_2b",
        "variant",
        "sub_issue_count",
        "split_estimate_loc",
        "split_threshold",
        "warning",
        "plan_estimate_loc",
        "final_diff_loc",
        "size_over",
    }
)
_VALID_VARIANTS = {"complete", "handed-off", "decomposed-no-handoff", "no-pr"}


_NOTE_MAX_CHARS = 500


def record_note(run_dir: str, key: str, value: str) -> dict[str, Any]:
    """Store a short string under run.json's `notes`; `warning` appends (with
    the current attempt in the index-aligned `warning_attempt` list), every
    other key overwrites. Never touches phase_state."""
    if key not in NOTE_KEYS:
        raise ValueError(f"key must be one of {sorted(NOTE_KEYS)}, got {key!r}")
    if key == "variant" and value not in _VALID_VARIANTS:
        raise ValueError(
            f"variant must be one of {sorted(_VALID_VARIANTS)}, got {value!r}"
        )
    value = value[:_NOTE_MAX_CHARS]
    record = _read_run(run_dir)
    notes = record.setdefault("notes", {})
    if key == "warning":
        warnings = notes.setdefault("warning", [])
        attempts = notes.setdefault("warning_attempt", [])
        attempts += [1] * (len(warnings) - len(attempts))
        warnings.append(value)
        attempts.append(_attempt(record))
    else:
        notes[key] = value
    _write_run(run_dir, record)
    return record


_PHASE_ORDER = (
    ("phase1", "phase1"),
    ("phase2", "phase2"),
    ("phase3", "phase3archive"),
    ("phase4", "phase4"),
    ("phase5", "phase5"),
    ("phase6", "phase6"),
)
# Archive is informational, a non-converged loop still runs Phase 6, and a
# failed acceptance dispatch still prints the summary; a phase1/phase2
# failure means the run stopped there.
_CONTINUES_AFTER_FAILURE = {"phase3archive", "phase5", "phase6"}
_STOPPED_VARIANTS = {"handed-off", "decomposed-no-handoff", "no-pr"}


def current_phase(run_dir: str) -> dict[str, Any]:
    """Return the next phase to run and the unchanged phase_state."""
    record = _read_run(run_dir)
    state = record["phase_state"]
    if record.get("notes", {}).get("variant") in _STOPPED_VARIANTS:
        return {"next": "summary", "phase_state": state}
    keys = [key for _, key in _PHASE_ORDER]
    for i, (name, key) in enumerate(_PHASE_ORDER):
        status = state.get(key)
        done = (
            status == "success"
            or (status == "failure" and key in _CONTINUES_AFTER_FAILURE)
            or any(later in state for later in keys[i + 1 :])
        )
        if not done:
            return {"next": name, "phase_state": state}
    return {"next": "summary", "phase_state": state}


_REQUIRED_RESUME_ARTIFACTS = ("ticket.md", "implementation-plan.md")


def _artifact_hashes_match(context_dir: str, artifact_hashes: dict[str, str]) -> bool:
    """True only if every artifact Phases 1-2 must have produced is present
    in artifact_hashes with a hash that still matches the file on disk. An
    empty or partial map (e.g. record-artifact-hash silently failed) is a
    mismatch, not a vacuous pass — resuming must skip Phases 1-4 only when
    their output is provably unchanged, never just because there's nothing
    on record to contradict."""
    if not all(name in artifact_hashes for name in _REQUIRED_RESUME_ARTIFACTS):
        return False
    for name, expected_hash in artifact_hashes.items():
        path = pathlib.Path(context_dir) / name
        if not path.exists():
            return False
        if _hash_file(str(path)) != expected_hash:
            return False
    return True


def find_resumable_run(
    context_dir: str, ticket: int | str, base_sha: str
) -> dict[str, Any] | None:
    """Find the most recent run dir under context_dir/runs/ that is safe to
    resume for `ticket` at the current `base_sha`: same ticket, schema
    version matches, phase5 recorded as `started` (dispatched but the
    process died before a terminal status was written — covers hard aborts:
    crash, context-limit, user interruption) or `failure` (a clean abort the
    sub-agent itself reported), base SHA unchanged since the run started,
    and every artifact Phases 1-2 must have produced is present with a hash
    that still matches the file on disk. `base_sha` here is not the SHA
    init_run captured — the orchestrator overwrites it via update_base_sha
    immediately before Phase 5 dispatches, once Phase 3's implementation
    commit+push (and Phase 4) have already run, so it reflects the git
    state Phase 5 itself started from. Comparing against that refreshed
    value means this check does not trip on the run's own Phase 3/4 commits
    — but the refresh happens only once, before Phase 5 dispatch, so any
    commit made *during* Phase 5 (each fixed loop iteration commits via
    auto_commit.py) moves HEAD past the recorded SHA too. Resume therefore
    only matches aborts that happened before the first Phase 5 loop commit;
    later aborts (and any manual checkout/reset/rebase, including simply
    re-invoking from a different branch than the run's feature branch) fall
    through to a fresh run — safe, just not resumed.
    `epic` is stored as metadata only and is not part of this match — a
    ticket's epic assignment doesn't change mid-flight the way git/artifact
    state can.

    The ticket check runs before every other check, so a run dir for a
    different ticket is never even inspected for staleness by this
    invocation — it isn't stale, it's just not this run's to touch. Any
    candidate that fails a check (wrong ticket, schema mismatch, corrupt
    JSON, wrong phase5 status, base SHA drift, artifact drift) is left in
    place, untouched — this function never mutates the filesystem; "fail
    safely" is the whole mechanism, there is no separate quarantine step."""
    runs_dir = pathlib.Path(context_dir) / "runs"
    if not runs_dir.exists():
        return None
    candidates = sorted(
        (d for d in runs_dir.iterdir() if d.is_dir()),
        key=lambda d: d.name,
        reverse=True,
    )
    for candidate in candidates:
        run_json = candidate / _RUN_JSON_FILENAME
        if not run_json.exists():
            continue
        try:
            data = json.loads(run_json.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        if data.get("ticket") != ticket:
            continue
        if data.get("schema_version") != SCHEMA_VERSION:
            continue
        if data.get("phase_state", {}).get("phase5") not in ("started", "failure"):
            continue
        if data.get("base_sha") != base_sha:
            continue
        if not _artifact_hashes_match(context_dir, data.get("artifact_hashes", {})):
            continue
        return {**data, "run_dir": str(candidate)}
    return None


_READ_ONLY = {"find-resumable", "current-phase"}


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="run_state")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("--run-dir", required=True)
    p_init.add_argument("--source", required=True)
    p_init.add_argument("--ticket", required=True)
    p_init.add_argument("--epic", default=None)
    p_init.add_argument("--ticket-source", choices=["github", "jira"], default="github")
    p_init.add_argument("--base-sha", required=True)
    p_init.add_argument("--github-repo", default=None)
    p_init.add_argument("--pr-base", default=None)
    p_init.add_argument("--flag", action="append", default=None)

    p_resume = sub.add_parser("resume")
    p_resume.add_argument("--run-dir", required=True)
    p_resume.add_argument("--pr-base", default=None)
    p_resume.add_argument("--flag", action="append", default=None)

    p_phase = sub.add_parser("update-phase")
    p_phase.add_argument("--run-dir", required=True)
    p_phase.add_argument("--phase", required=True)
    p_phase.add_argument("--status", required=True)

    p_base_sha = sub.add_parser("update-base-sha")
    p_base_sha.add_argument("--run-dir", required=True)
    p_base_sha.add_argument("--base-sha", required=True)

    p_hash = sub.add_parser("record-artifact-hash")
    p_hash.add_argument("--run-dir", required=True)
    p_hash.add_argument("--name", required=True)
    p_hash.add_argument("--path", required=True)

    p_loop = sub.add_parser("record-loop-decision")
    p_loop.add_argument("--run-dir", required=True)
    p_loop.add_argument("--tier", required=True)
    p_loop.add_argument("--trigger", default=None)
    p_loop.add_argument("--rounds", required=True, type=int)
    p_loop.add_argument("--outcome", required=True)

    p_drift = sub.add_parser("record-scope-drift")
    p_drift.add_argument("--run-dir", required=True)
    p_drift.add_argument("--undeclared", required=True, type=int)

    p_lint = sub.add_parser("record-plan-lint")
    p_lint.add_argument("--run-dir", required=True)
    p_lint.add_argument("--findings", required=True, type=int)

    p_acc = sub.add_parser("record-acceptance")
    p_acc.add_argument("--run-dir", required=True)
    p_acc.add_argument("--met", required=True, type=int)
    p_acc.add_argument("--verified-met", required=True, type=int)

    p_note = sub.add_parser("record-note")
    p_note.add_argument("--run-dir", required=True)
    p_note.add_argument("--key", required=True)
    p_note_value = p_note.add_mutually_exclusive_group(required=True)
    p_note_value.add_argument("--value")
    p_note_value.add_argument("--value-file")

    p_current = sub.add_parser("current-phase")
    p_current.add_argument("--run-dir", required=True)

    p_find = sub.add_parser("find-resumable")
    p_find.add_argument("--context-dir", required=True)
    p_find.add_argument("--ticket", required=True)
    p_find.add_argument("--ticket-source", choices=["github", "jira"], default="github")
    p_find.add_argument("--base-sha", required=True)

    argv = sys.argv[1:] if argv is None else argv
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        # argparse already printed usage to stderr; mutating commands fail soft
        if (
            exc.code == 0
            or not argv
            or argv[0] not in sub.choices
            or argv[0] in _READ_ONLY
        ):
            raise
        print(json.dumps({"status": "warning", "error": "invalid arguments"}))
        return 0

    try:
        if args.command in ("init", "find-resumable"):
            args.ticket = parse_ticket(
                args.ticket, args.ticket_source, flag="--ticket-source"
            )
        if args.command == "init":
            if args.epic is not None:
                args.epic = parse_ticket(
                    args.epic, args.ticket_source, flag="--ticket-source"
                )
            result = init_run(
                args.run_dir,
                args.source,
                args.ticket,
                args.epic,
                args.base_sha,
                args.github_repo,
                args.pr_base,
                args.flag,
                args.ticket_source,
            )
        elif args.command == "resume":
            result = resume_run(args.run_dir, args.pr_base, args.flag)
        elif args.command == "update-phase":
            result = update_phase(args.run_dir, args.phase, args.status)
        elif args.command == "update-base-sha":
            result = update_base_sha(args.run_dir, args.base_sha)
        elif args.command == "record-artifact-hash":
            result = record_artifact_hash(args.run_dir, args.name, args.path)
        elif args.command == "record-loop-decision":
            result = record_loop_decision(
                args.run_dir, args.tier, args.trigger, args.rounds, args.outcome
            )
        elif args.command == "record-scope-drift":
            result = record_scope_drift(args.run_dir, args.undeclared)
        elif args.command == "record-plan-lint":
            result = record_plan_lint(args.run_dir, args.findings)
        elif args.command == "record-acceptance":
            result = record_acceptance(args.run_dir, args.met, args.verified_met)
        elif args.command == "record-note":
            value = args.value
            if args.value_file is not None:
                value = pathlib.Path(args.value_file).read_text().strip()
            result = record_note(args.run_dir, args.key, value)
        elif args.command == "current-phase":
            result = current_phase(args.run_dir)
        else:  # find-resumable
            found = find_resumable_run(args.context_dir, args.ticket, args.base_sha)
            result = (
                {"resumable": False} if found is None else {"resumable": True, **found}
            )
    except Exception as exc:  # noqa: BLE001 — never-crash backstop
        error = f"{type(exc).__name__}: {exc}"
        if args.command in _READ_ONLY:
            print(json.dumps({"status": "failed", "error": error}))
            return 1
        print(json.dumps({"status": "warning", "error": error}))
        return 0

    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
