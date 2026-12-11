"""Reconcile ledger.json with a round's curated meta-critic output (Phase B)."""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import stat
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, cast

from normalize_diff import DiffPayload, canonical_key, diff_snippet, snippet_fingerprint
from validate_shapes import extract_json_object, validate_meta_critic_output

SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}
_CONTENT_KEYS = (
    "root_cause_category",
    "severity",
    "title",
    "explanation",
    "suggestion",
    "guidance_section",
)
_REQUIRED_ENTRY_KEYS = ("id", "canonical_key", "status", "sources")
_TERMINAL = {"resolved", "withdrawn"}


class _CuratedError(ValueError):
    pass


def _record(issue: dict[str, Any], payload: DiffPayload) -> dict[str, Any]:
    loc = issue["location"]
    lines = diff_snippet(payload, loc["file"], loc["start_line"], loc["end_line"])
    fp = snippet_fingerprint(lines)
    return {
        "canonical_key": canonical_key(loc["file"], issue["root_cause_category"], fp),
        **{k: issue[k] for k in _CONTENT_KEYS if k in issue},
        "location": {**loc, "snippet_fingerprint": fp},
        "sources": issue["sources"],
    }


def _has_source(record: dict[str, Any], reviewer: str, source_issue_id: Any) -> bool:
    return any(
        s.get("reviewer") == reviewer and s.get("source_issue_id") == source_issue_id
        for s in record["sources"]
    )


def _merge_sources(
    existing: list[dict[str, Any]], gone: set[str], incoming: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    kept = [s for s in existing if s.get("reviewer") not in gone]
    seen = {(s.get("reviewer"), s.get("source_issue_id")) for s in kept}
    return kept + [
        s for s in incoming if (s.get("reviewer"), s.get("source_issue_id")) not in seen
    ]


def reconcile(
    ledger: list[dict[str, Any]],
    curated: list[dict[str, Any]],
    payload: dict[str, Any],
    reviewer_outputs: list[dict[str, Any]],
    round_num: int,
    run_id: str,
    min_severity: str,
    add_only: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Apply Stage 1 reconciliation and return the new ledger and summary."""
    threshold = SEVERITY_RANK[min_severity]
    new = copy.deepcopy(ledger)
    records = [_record(c, cast(DiffPayload, payload)) for c in copy.deepcopy(curated)]
    by_key: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in new:
        by_key[entry["canonical_key"]].append(entry)
    by_id = {e["id"]: e for e in new}

    withdrew: defaultdict[str, set[str]] = defaultdict(set)
    directed: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    for out in reviewer_outputs:
        actions: list[dict[str, Any]] = out.get("prior_issue_actions") or []
        for action in actions:
            entry = by_id.get(action.get("issue_id"))
            if entry is None or entry["status"] in _TERMINAL:
                continue
            disposition = action.get("disposition")
            if disposition == "withdrawn":
                withdrew[entry["id"]].add(out["reviewer"])
            elif disposition in ("still_applies", "superseded"):
                directed.append((out["reviewer"], action, entry))
    # A still_applies listed first must not block another reviewer's superseded.
    directed.sort(key=lambda d: d[1]["disposition"] != "superseded")

    claimed: set[str] = set()
    carried: list[str] = []
    pending: list[int] = []
    seen: dict[str, dict[str, Any] | None] = {}
    for n, rec in enumerate(records):
        key = rec["canonical_key"]
        if key in seen:
            target = seen[key]
            if target is not None:
                target["sources"] = _merge_sources(
                    target["sources"], set(), rec["sources"]
                )
            continue
        candidates = by_key[key]
        if add_only:
            candidates = sorted(candidates, key=lambda e: e["status"] in _TERMINAL)
        entry = next((e for e in candidates if e["id"] not in claimed), None)
        if entry is None:
            pending.append(n)
            if add_only:
                seen[key] = rec
            continue
        claimed.add(entry["id"])
        if add_only:
            if entry["status"] not in _TERMINAL:
                seen[key] = None
                continue
            seen[key] = entry
        entry.update(
            {k: v for k, v in rec.items() if k not in ("guidance_section", "sources")},
            sources=_merge_sources(
                entry["sources"], withdrew[entry["id"]], rec["sources"]
            ),
            status="open",
            last_seen_round=round_num,
        )
        carried.append(entry["id"])

    resolved: list[str] = []
    withdrawn: list[str] = []
    if not add_only:
        taken: set[int] = set()
        for reviewer, action, entry in directed:
            if entry["id"] in claimed:
                continue
            claimed.add(entry["id"])
            replacement = action.get("replacement_source_issue_id")
            n = next(
                (
                    k
                    for k in pending
                    if action["disposition"] == "superseded"
                    and k not in taken
                    and _has_source(records[k], reviewer, replacement)
                ),
                None,
            )
            gone = withdrew[entry["id"]]
            if n is None:
                entry["sources"] = _merge_sources(entry["sources"], gone, [])
            else:
                taken.add(n)
                rec = records[n]
                sources = _merge_sources(entry["sources"], gone, rec["sources"])
                entry.pop("guidance_section", None)
                entry.update(rec, sources=sources)
            if entry["status"] in ("open", "accepted", "modified"):
                entry["status"] = "open"
            entry["last_seen_round"] = round_num
            carried.append(entry["id"])
        pending = [n for n in pending if n not in taken]

        rerun = {o["reviewer"] for o in reviewer_outputs}
        for entry in new:
            if entry["id"] in claimed or entry["status"] in _TERMINAL:
                continue
            gone = withdrew[entry["id"]]
            attributable = {s.get("reviewer") for s in entry["sources"]} & rerun
            if attributable and attributable <= gone:
                entry["status"] = "withdrawn"
                withdrawn.append(entry["id"])
                continue
            if attributable and entry["status"] in ("accepted", "modified"):
                entry["status"] = "resolved"
                resolved.append(entry["id"])
            entry["sources"] = _merge_sources(entry["sources"], gone, [])

    id_re = re.compile(rf"AR-{re.escape(run_id)}-(\d+)")
    seq = max(
        (int(m.group(1)) for e in new if (m := id_re.fullmatch(str(e["id"])))),
        default=0,
    )
    added: list[str] = []
    for n in pending:
        seq += 1
        issue_id = f"AR-{run_id}-{seq:03d}"
        new.append(
            {
                "id": issue_id,
                **records[n],
                "status": "open",
                "first_seen_round": round_num,
                "last_seen_round": round_num,
            }
        )
        added.append(issue_id)

    by_reviewer: Counter[str] = Counter()
    total = 0
    for entry in new:
        if entry["status"] == "open" and SEVERITY_RANK[entry["severity"]] >= threshold:
            total += 1
            by_reviewer.update({s.get("reviewer") for s in entry["sources"]})
    return new, {
        "added": added,
        "carried": carried,
        "resolved": resolved,
        "withdrawn": withdrawn,
        "open_blocking_total": total,
        "open_blocking_by_reviewer": dict(by_reviewer),
    }


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _check_ledger(ledger: Any) -> list[dict[str, Any]]:
    if not isinstance(ledger, list):
        raise ValueError("ledger.json must be a JSON array")
    for i, entry in enumerate(cast(list[Any], ledger)):
        if not isinstance(entry, dict) or any(
            k not in entry for k in _REQUIRED_ENTRY_KEYS
        ):
            raise ValueError(
                f"ledger.json[{i}] must be an object with {list(_REQUIRED_ENTRY_KEYS)}"
            )
        if not isinstance(cast(dict[str, Any], entry)["sources"], list):
            raise ValueError(f"ledger.json[{i}].sources must be an array")
    return cast(list[dict[str, Any]], ledger)


def _file_mode(path: Path) -> int:
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        return 0o666 & ~umask


def _run(args: argparse.Namespace) -> dict[str, Any]:
    if args.round < 1:
        raise ValueError("--round must be >= 1")
    run_dir = Path(args.run_dir)
    run_id = _load(run_dir / "run.json").get("run_id")
    if not isinstance(run_id, str) or not run_id:
        raise ValueError("run.json has no run_id")
    ledger_path = run_dir / "ledger.json"
    prior = _check_ledger(_load(ledger_path) if ledger_path.exists() else [])
    diff = _load(Path(args.diff))
    payload = diff.get("diff_payload", diff)
    outputs: Any = []
    if args.reviewer_outputs:
        outputs = _load(Path(args.reviewer_outputs))["reviewer_outputs"]
        if not isinstance(outputs, list):
            raise ValueError("reviewer_outputs must be an array")
    try:
        text = Path(args.curated).read_text(encoding="utf-8")
        curated = json.loads(extract_json_object(text))
        validate_meta_critic_output(curated)
    except (OSError, ValueError) as exc:
        raise _CuratedError(str(exc)) from exc

    new, summary = reconcile(
        prior,
        curated["curated_issues"],
        payload,
        cast(list[dict[str, Any]], outputs),
        args.round,
        run_id,
        args.min_severity,
        args.add_only,
    )
    fd, tmp = tempfile.mkstemp(dir=run_dir, prefix=".ledger-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(new, fh, indent=2)
        os.chmod(tmp, _file_mode(ledger_path))
        os.replace(tmp, ledger_path)
    except BaseException:
        os.unlink(tmp)
        raise
    return {"status": "ok", **summary}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("reconcile")
    r.add_argument("--run-dir", required=True)
    r.add_argument("--round", type=int, required=True)
    r.add_argument("--min-severity", required=True, choices=list(SEVERITY_RANK))
    r.add_argument("--curated", required=True)
    r.add_argument("--diff", required=True)
    r.add_argument("--reviewer-outputs")
    r.add_argument("--add-only", action="store_true")
    try:
        try:
            args = parser.parse_args(argv)
        except SystemExit as exc:
            raise ValueError("invalid arguments") from exc
        result = _run(args)
    except _CuratedError as exc:
        print(
            json.dumps({"status": "error", "failure_mode": "FM-8", "error": str(exc)})
        )
        return 1
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
