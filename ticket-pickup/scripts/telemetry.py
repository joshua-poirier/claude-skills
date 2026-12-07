"""Run-cost telemetry for /ticket-pickup: records per-sub-agent-call metrics
and reports run totals. The schema stores only identifiers and byte counts,
never prompt/output text, so credentials and raw ticket/PR content cannot
appear in the metrics file."""

import datetime
import json
import os
import pathlib
import re
import time
from typing import Any, cast

from headless import parse_stream

_METRICS_FILENAME = "metrics.jsonl"
_VALID_STATUSES = {"success", "failure", "timeout"}
_ARTIFACT_FILENAMES = ("ticket.md", "implementation-plan.md", "self-improvement.md")
_USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)


def record_call(
    run_dir: str,
    phase: str,
    purpose: str,
    model: str,
    elapsed_s: float,
    prompt_bytes: int,
    output_bytes: int,
    status: str,
    started_at: str | None = None,
    ended_at: str | None = None,
) -> dict[str, Any]:
    """Append one sub-agent call record as a JSON line under run_dir/metrics.jsonl.

    Callers pass only byte counts, never prompt/output text — this is what
    keeps credentials, raw ticket/PR content, and full prompts structurally
    out of the metrics file (see output-schema note in the module docstring).
    started_at/ended_at (ISO-8601 with offset) are omitted from the record
    when not passed; tokens() uses them to window transcript usage."""
    if status not in _VALID_STATUSES:
        raise ValueError(
            f"status must be one of {sorted(_VALID_STATUSES)}, got {status!r}"
        )
    record: dict[str, Any] = {
        "phase": phase,
        "purpose": purpose,
        "model": model,
        "elapsed_s": elapsed_s,
        "prompt_bytes": prompt_bytes,
        "output_bytes": output_bytes,
        "status": status,
    }
    if started_at is not None:
        record["started_at"] = started_at
    if ended_at is not None:
        record["ended_at"] = ended_at
    path = pathlib.Path(run_dir)
    path.mkdir(parents=True, exist_ok=True)
    with (path / _METRICS_FILENAME).open("a") as f:
        f.write(json.dumps(record) + "\n")
    return record


def _now() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="milliseconds")


def _pending_path(run_dir: str, purpose: str) -> pathlib.Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", purpose):  # used in a filename
        raise ValueError(f"invalid purpose: {purpose!r}")
    return pathlib.Path(run_dir) / f"pending-{purpose}.json"


def start_call(
    run_dir: str, phase: str, purpose: str, model: str, prompt_bytes: int = 0
) -> dict[str, Any]:
    """Stash a dispatch's start state; end_call turns it into a timed record.
    One in-flight dispatch per purpose: a repeat start overwrites."""
    path = _pending_path(run_dir, purpose)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "phase": phase,
                "model": model,
                "prompt_bytes": prompt_bytes,
                "started_at": _now(),
                "monotonic": time.monotonic(),
            }
        )
    )
    return {"status": "started"}


def end_call(
    run_dir: str, purpose: str, status: str, output_bytes: int = 0
) -> dict[str, Any]:
    """Record the call started by start_call. A missing or unreadable pending
    file yields an untimed record (elapsed 0, no timestamps)."""
    path = _pending_path(run_dir, purpose)
    try:
        p = json.loads(path.read_text())
        started_at = str(p["started_at"])
        _ts(started_at)
        timing: dict[str, Any] = {
            "phase": str(p["phase"]),
            "model": str(p["model"]),
            "prompt_bytes": int(p["prompt_bytes"]),
            "elapsed_s": max(0.0, time.monotonic() - float(p["monotonic"])),
            "started_at": started_at,
            "ended_at": _now(),
        }
    except (OSError, ValueError, KeyError, TypeError):
        timing = {
            "phase": "unknown",
            "model": "unknown",
            "prompt_bytes": 0,
            "elapsed_s": 0.0,
        }
    record = record_call(
        run_dir, purpose=purpose, status=status, output_bytes=output_bytes, **timing
    )
    path.unlink(missing_ok=True)
    return record


def record_child(
    run_dir: str,
    phase: str,
    purpose: str,
    model: str,
    log: str,
    started_at: str,
    ended_at: str,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Append one headless child-session record built from its stream-json log.
    session_id overrides the log's, for a child killed before it emitted one."""
    elapsed_s = max(0.0, (_ts(ended_at) - _ts(started_at)).total_seconds())
    parsed = parse_stream(log)
    record: dict[str, Any] = {
        "phase": phase,
        "purpose": purpose,
        "model": model,
        "status": "success" if parsed["ok"] else "failure",
        "elapsed_s": elapsed_s,
        "started_at": started_at,
        "ended_at": ended_at,
        "session_id": session_id or parsed["session_id"],
        "usage": parsed["usage"],
        "model_usage": parsed["model_usage"],
        "total_cost_usd": parsed["total_cost_usd"],
    }
    path = pathlib.Path(run_dir)
    path.mkdir(parents=True, exist_ok=True)
    with (path / _METRICS_FILENAME).open("a") as f:
        f.write(json.dumps(record) + "\n")
    return record


def _ts(s: str) -> datetime.datetime:
    dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:  # naive vs aware datetimes cannot be compared
        raise ValueError(f"timestamp has no UTC offset: {s!r}")
    return dt


def _null(reason: str) -> dict[str, Any]:
    return {"tokens": None, "reason": reason}


def _zero() -> dict[str, int]:
    return dict.fromkeys(_USAGE_KEYS, 0)


def _usage_by_message(
    files: list[pathlib.Path],
) -> dict[Any, tuple[datetime.datetime, list[int]]]:
    # message.id -> (earliest timestamp, per-counter max). A streamed
    # response is written once per content block under one id, and only
    # the later records carry the full output_tokens — first-wins dedup
    # undercounts output by ~half on real transcripts.
    by_id: dict[Any, tuple[datetime.datetime, list[int]]] = {}
    for f in files:
        with f.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                    m: dict[str, Any] = d.get("message") or {}
                    mid: Any = m.get("id")
                    if d.get("type") != "assistant" or not mid:
                        continue
                    when = _ts(d["timestamp"])
                    usage: dict[str, Any] = m.get("usage") or {}
                    # top-level usage omits server-side advisor calls; the
                    # iterations list (when present) covers them too
                    its: list[Any] = usage.get("iterations") or [usage]
                    counts = [sum(int(i.get(k) or 0) for i in its) for k in _USAGE_KEYS]
                    prev = by_id.get(mid)
                except (KeyError, ValueError, TypeError, AttributeError):
                    continue  # one bad line never nulls the report
                if prev is not None:
                    when = min(when, prev[0])
                    counts = [max(a, b) for a, b in zip(prev[1], counts, strict=True)]
                by_id[mid] = (when, counts)
    return by_id


def tokens(
    run_dir: str, projects_dir: str | None = None, cwd: str | None = None
) -> dict[str, Any]:
    """Sum Claude Code transcript usage (main session plus sub-agent files)
    per timed metrics record (record_call or record_child: controller
    activity while a child runs belongs to that child's phase),
    deduplicated by message.id (per-counter max
    across the id's records, attributed by its earliest timestamp).
    Overlapping windows (backgrounded dispatches): first matching record wins
    — ponytail: no proportional split, upgrade only if overlap skews a
    decision. total = attributed + unattributed. Records before the
    run's start (the UTC timestamp prefix of the run dir name, i.e. RUN_ID)
    are skipped, so earlier activity in the same session — e.g. a prior
    /epic-pickup node — is not billed to this run; no bound when the name
    has no such prefix. Child records (record_child) add their own transcript's
    usage (or the record's usage when unreadable) to their phase/purpose and
    to the controller/children/total split. Never raises; any failure is
    {"tokens": None, "reason": ...}."""
    try:
        sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
        if not sid:
            return _null("CLAUDE_CODE_SESSION_ID unset")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", sid):  # used in a path, a glob, an rglob
            return _null("invalid CLAUDE_CODE_SESSION_ID")
        base = (
            pathlib.Path(projects_dir)
            if projects_dir
            else pathlib.Path.home() / ".claude" / "projects"
        )
        slug = re.sub(r"[^A-Za-z0-9]", "-", cwd or os.getcwd())
        main = base / slug / f"{sid}.jsonl"
        if not main.exists():  # telemetry's cwd may not be the session launch dir
            main = next(base.glob(f"*/{sid}.jsonl"), main)
        if not main.exists():
            return _null(f"transcript not found: {main}")
        metrics = pathlib.Path(run_dir) / _METRICS_FILENAME
        rows: list[Any] = []
        if metrics.exists():
            for ln in metrics.read_text(errors="replace").splitlines():
                if not ln.strip():
                    continue
                try:
                    rows.append(json.loads(ln))
                except json.JSONDecodeError:
                    rows.append(None)  # corrupt line: counted as untimed
        if not rows:
            return _null("no metrics.jsonl records")
        windows: list[tuple[datetime.datetime, datetime.datetime, str, str]] = []
        for r in rows:
            try:
                windows.append(
                    (_ts(r["started_at"]), _ts(r["ended_at"]), r["phase"], r["purpose"])
                )
            except (KeyError, ValueError, TypeError, AttributeError):
                pass  # untimed/bad record: its usage lands in unattributed
        try:
            run_start: datetime.datetime | None = datetime.datetime.strptime(
                pathlib.Path(run_dir).name[:16], "%Y%m%dT%H%M%SZ"
            ).replace(tzinfo=datetime.UTC)
        except ValueError:
            run_start = None
        out: dict[str, Any] = {
            "total": _zero(),
            "by_phase": {},
            "by_purpose": {},
            "unattributed": _zero(),
            "untimed_calls": len(rows) - len(windows),
        }
        by_id = _usage_by_message([main, *sorted((main.parent / sid).rglob("*.jsonl"))])
        for when, counts in by_id.values():
            if run_start is not None and when < run_start:
                continue  # earlier session activity, not this run
            hit = next((w for w in windows if w[0] <= when <= w[1]), None)
            buckets = (
                [out["unattributed"]]
                if hit is None
                else [
                    out["by_phase"].setdefault(hit[2], _zero()),
                    out["by_purpose"].setdefault(hit[3], _zero()),
                ]
            )
            for k, n in zip(_USAGE_KEYS, counts, strict=True):
                out["total"][k] += n
                for b in buckets:
                    b[k] += n
        if not any(out["total"].values()):  # no usage found / transcript format changed
            return _null("no assistant usage records found in transcript")
        out["controller"] = dict(out["total"])
        out["children"] = _zero()
        for row in rows:
            if not isinstance(row, dict) or "session_id" not in row:
                continue
            r = cast("dict[str, Any]", row)
            if not isinstance(r.get("phase"), str) or not isinstance(
                r.get("purpose"), str
            ):
                continue
            csid: Any = r["session_id"]
            found = (
                sorted(base.glob(f"*/{csid}.jsonl"))
                if isinstance(csid, str) and re.fullmatch(r"[A-Za-z0-9_-]+", csid)
                else []
            )
            counts: list[int] | None = None
            if found:
                t = found[0]
                try:
                    by_msg = _usage_by_message(
                        [t, *sorted((t.parent / csid).rglob("*.jsonl"))]
                    )
                    counts = [
                        sum(v[1][i] for v in by_msg.values())
                        for i in range(len(_USAGE_KEYS))
                    ]
                except OSError:
                    counts = None
            if counts is None or not any(counts):
                raw = r.get("usage")
                u = cast("dict[str, Any]", raw) if isinstance(raw, dict) else {}
                counts = [v if type(v) is int else 0 for v in map(u.get, _USAGE_KEYS)]
            buckets = [
                out["children"],
                out["total"],
                out["by_phase"].setdefault(r.get("phase"), _zero()),
                out["by_purpose"].setdefault(r.get("purpose"), _zero()),
            ]
            for k, n in zip(_USAGE_KEYS, counts, strict=True):
                for b in buckets:
                    b[k] += n
        return out
    except Exception as exc:  # noqa: BLE001 — fail soft, telemetry is never a gate
        return _null(f"{type(exc).__name__}: {exc}")


def summarize(run_dir: str, context_dir: str = ".context") -> dict[str, Any]:
    """Read back metrics.jsonl for the call/failure counts and sum the known
    artifact filenames' *current* on-disk sizes under context_dir for the
    working-set total — there is no persisted artifact-size snapshot to read
    back. Never raises on a missing run dir, missing metrics file, or
    missing artifact files — an instrumentation-free run still needs a
    summary to print."""
    path = pathlib.Path(run_dir)
    metrics_path = path / _METRICS_FILENAME
    call_count = 0
    failure_count = 0
    if metrics_path.exists():
        for line in metrics_path.read_text().splitlines():
            if not line.strip():
                continue
            call_count += 1
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if record.get("status") == "failure":
                failure_count += 1
    context_path = pathlib.Path(context_dir)
    working_set_bytes = 0
    for name in _ARTIFACT_FILENAMES:
        try:
            working_set_bytes += (context_path / name).stat().st_size
        except FileNotFoundError:
            continue
    return {
        "call_count": call_count,
        "failure_count": failure_count,
        "working_set_bytes": working_set_bytes,
        "tokens": tokens(run_dir),
    }


_READ_ONLY = {"summarize", "tokens"}


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="telemetry")
    sub = parser.add_subparsers(dest="command", required=True)

    p_call = sub.add_parser("record-call")
    p_call.add_argument("--run-dir", required=True)
    p_call.add_argument("--phase", required=True)
    p_call.add_argument("--purpose", required=True)
    p_call.add_argument("--model", required=True)
    p_call.add_argument("--elapsed-s", required=True, type=float)
    p_call.add_argument("--prompt-bytes", required=True, type=int)
    p_call.add_argument("--output-bytes", required=True, type=int)
    p_call.add_argument("--status", required=True)
    p_call.add_argument("--started-at")
    p_call.add_argument("--ended-at")

    p_child = sub.add_parser("record-child")
    for flag in (
        "--run-dir",
        "--phase",
        "--purpose",
        "--model",
        "--log",
        "--started-at",
        "--ended-at",
    ):
        p_child.add_argument(flag, required=True)
    p_child.add_argument("--session-id")

    p_start = sub.add_parser("start")
    p_start.add_argument("--run-dir", required=True)
    p_start.add_argument("--phase", required=True)
    p_start.add_argument("--purpose", required=True)
    p_start.add_argument("--model", required=True)
    p_start.add_argument("--prompt-bytes", type=int, default=0)

    p_end = sub.add_parser("end")
    p_end.add_argument("--run-dir", required=True)
    p_end.add_argument("--purpose", required=True)
    p_end.add_argument("--status", required=True)
    p_end.add_argument("--output-bytes", type=int, default=0)

    p_summary = sub.add_parser("summarize")
    p_summary.add_argument("--run-dir", required=True)
    p_summary.add_argument("--context-dir", default=".context")

    p_tokens = sub.add_parser("tokens")
    p_tokens.add_argument("--run-dir", required=True)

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
        if args.command == "record-call":
            result = record_call(
                args.run_dir,
                args.phase,
                args.purpose,
                args.model,
                args.elapsed_s,
                args.prompt_bytes,
                args.output_bytes,
                args.status,
                args.started_at,
                args.ended_at,
            )
        elif args.command == "record-child":
            result = record_child(
                args.run_dir,
                args.phase,
                args.purpose,
                args.model,
                args.log,
                args.started_at,
                args.ended_at,
                args.session_id,
            )
        elif args.command == "start":
            result = start_call(
                args.run_dir, args.phase, args.purpose, args.model, args.prompt_bytes
            )
        elif args.command == "end":
            result = end_call(
                args.run_dir, args.purpose, args.status, args.output_bytes
            )
        elif args.command == "summarize":
            result = summarize(args.run_dir, args.context_dir)
        else:
            result = tokens(args.run_dir)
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
