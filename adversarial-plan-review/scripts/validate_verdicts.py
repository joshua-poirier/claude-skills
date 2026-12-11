"""Mechanical evidence check for plan-reviser `rejected`/`deferred` verdicts (#522).

Given the parsed verdicts array, the pre-revision plan, the optional ticket
body and the repo root, report which `rejected` verdicts lack verifiable
`evidence` (kind `plan-quote`, `ticket-quote` or `repo-ref`) and emit a
per-verdict detail list for the run-metrics log.

Fail-soft contract: the library layer raises on structurally invalid input
(non-list `verdicts`); each individual malformed verdict fails closed
(`evidence_ok: false`) without affecting the others. The CLI layer turns
read/parse/shape errors into exit code 2 so the caller can warn and continue.

`--skip-evidence` (requires `--ledger`, no `--plan`) skips the evidence check
and reports `unsupported_rejections: null`, for when the pre-revision plan
snapshot is unavailable.

With `--ledger`, also report ledger issues lacking a known verdict and the
verdict counts; `--summary-out` then writes the Plan Revision Summary
(header from `--run-json`) when none are missing.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any


def _norm(s: str) -> str:
    return " ".join(s.split())


def _cap(s: str, limit: int = 300) -> str:
    if len(s) <= limit:
        return s
    m = re.match(r"(.*\S)\s", s[:limit], re.DOTALL)
    return (m.group(1) if m else s[: limit - 1]) + "…"


def _evidence_ok(
    evidence: Any, plan: str, ticket_body: str | None, repo_root: Path
) -> bool:
    if not isinstance(evidence, dict):
        return False
    kind = evidence.get("kind")  # pyright: ignore[reportUnknownVariableType]
    value = evidence.get("value")  # pyright: ignore[reportUnknownVariableType]
    if not isinstance(kind, str) or not isinstance(value, str) or not kind or not value:
        return False
    if kind == "plan-quote":
        return _norm(value) in _norm(plan)
    if kind == "ticket-quote":
        return ticket_body is not None and _norm(value) in _norm(ticket_body)
    if kind == "repo-ref":
        p = re.sub(r":\d+(-\d+)?$", "", value)
        if Path(p).is_absolute():
            return False
        root = repo_root.resolve()
        target = (root / p).resolve()
        return target.is_relative_to(root) and target.exists()
    return False


def validate_verdicts(
    verdicts: list[dict[str, Any]],
    plan: str,
    ticket_body: str | None,
    repo_root: Path,
) -> dict[str, Any]:
    if not isinstance(verdicts, list):  # pyright: ignore[reportUnnecessaryIsInstance]
        raise ValueError("verdicts must be a list")
    detail: list[dict[str, Any]] = []
    unsupported = 0
    for v in verdicts:
        if not isinstance(v, dict):  # pyright: ignore[reportUnnecessaryIsInstance]
            continue
        verdict = v.get("verdict")
        if verdict not in ("rejected", "deferred"):
            continue
        try:
            ok = _evidence_ok(v.get("evidence"), plan, ticket_body, repo_root)
        except (TypeError, AttributeError, ValueError, OSError):
            ok = False
        if verdict == "rejected" and not ok:
            unsupported += 1
        detail.append(
            {
                "issue_id": v.get("issue_id", ""),
                "verdict": verdict,
                "root_cause_category": v.get("root_cause_category", ""),
                "justification": _cap(str(v.get("justification") or "")),
                # deferred with no evidence is allowed
                "evidence_ok": ok or (verdict == "deferred" and "evidence" not in v),
            }
        )
    return {"unsupported_rejections": unsupported, "verdict_detail": detail}


_UNTITLED = "(untitled)"
_BUCKETS = ("accepted", "modified", "rejected", "deferred")


def _check_ledger_shape(ledger: list[Any]) -> None:
    for rec in ledger:
        if not (
            isinstance(rec, dict)
            and isinstance(rec.get("id"), str)  # pyright: ignore[reportUnknownMemberType]
            and isinstance(rec.get("title", ""), (str, type(None)))  # pyright: ignore[reportUnknownMemberType]
        ):
            raise ValueError(
                "ledger records need a string id and a string or null title"
            )


def _well_formed(verdicts: list[Any]) -> list[dict[str, Any]]:
    # malformed entries count as no verdict, so their issue surfaces as missing
    return [
        v  # pyright: ignore[reportUnknownVariableType]
        for v in verdicts
        if isinstance(v, dict)
        and isinstance(v.get("issue_id"), str)  # pyright: ignore[reportUnknownMemberType]
        and isinstance(v.get("verdict"), str)  # pyright: ignore[reportUnknownMemberType]
    ]


def _counts(verdicts: list[dict[str, Any]]) -> dict[str, int]:
    return {b: sum(v["verdict"] == b for v in verdicts) for b in _BUCKETS}


def check_ledger(verdicts: list[Any], ledger: list[dict[str, Any]]) -> dict[str, Any]:
    _check_ledger_shape(ledger)
    verdicts = _well_formed(verdicts)
    # an issue whose only verdicts are unknown values has no usable verdict
    seen = {v["issue_id"] for v in verdicts if v["verdict"] in _BUCKETS}
    return {
        "missing_verdicts": [
            {"id": r["id"], "title": r.get("title") or _UNTITLED}
            for r in ledger
            if r["id"] not in seen
        ],
        "verdict_counts": _counts(verdicts),
    }


def render_summary(verdicts: list[Any], run: dict[str, Any]) -> str:
    verdicts = _well_formed(verdicts)
    n = _counts(verdicts)
    lines = [
        "## Plan Revision Summary",
        f"Run: {run.get('run_id', '')} | Plan: {run.get('plan_path', '')}",
        "",
        f"Accepted: {n['accepted']} | Modified: {n['modified']} | "
        f"Pushed-back: {n['rejected']} | Deferred: {n['deferred']}",
        "",
        "### Per-Finding Verdicts",
        "",
    ]
    for v in sorted(verdicts, key=lambda v: v["issue_id"]):
        kind = v["verdict"]
        lines.append(f"**{v['issue_id']}** [{kind}] {v.get('title') or _UNTITLED}")
        if kind in ("accepted", "modified"):
            lines.append(f"  {v.get('implementer_notes') or ''}")
        elif kind in ("rejected", "deferred"):
            lines.append(f"  {v.get('justification') or ''}")
        lines.append("")
    lines += [
        "---",
        "Verdicts written to .adversarial-plan-review/verdicts-round-1.json",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verdicts", required=True)
    ap.add_argument("--plan")
    ap.add_argument("--skip-evidence", action="store_true")
    ap.add_argument("--ticket-body")
    ap.add_argument("--repo-root", default=".")
    ap.add_argument("--ledger")
    ap.add_argument("--run-json")
    ap.add_argument("--summary-out")
    args = ap.parse_args(argv)
    if (args.run_json or args.summary_out) and not args.ledger:
        ap.error("--run-json and --summary-out require --ledger")
    if args.skip_evidence and not args.ledger:
        ap.error("--skip-evidence requires --ledger")
    if not args.skip_evidence and not args.plan:
        ap.error("--plan is required unless --skip-evidence is given")
    try:
        data: Any = json.loads(Path(args.verdicts).read_text(encoding="utf-8"))
        # a non-object top level raises AttributeError on .get
        if args.skip_evidence:
            if not isinstance(data.get("verdicts"), list):
                raise ValueError("verdicts must be a list")
            result: dict[str, Any] = {
                "unsupported_rejections": None,
                "verdict_detail": [],
            }
        else:
            plan = Path(args.plan).read_text(encoding="utf-8")
            ticket = (
                Path(args.ticket_body).read_text(encoding="utf-8")
                if args.ticket_body
                else None
            )
            result = validate_verdicts(
                data.get("verdicts"), plan, ticket, Path(args.repo_root)
            )
        if args.ledger:
            ledger: Any = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
            run: Any = (
                json.loads(Path(args.run_json).read_text(encoding="utf-8"))
                if args.run_json
                else {}
            )
            if not isinstance(ledger, list) or not isinstance(run, dict):
                raise ValueError("ledger must be a list and run.json an object")
            result.update(check_ledger(data["verdicts"], ledger))  # pyright: ignore[reportUnknownArgumentType]
            if args.summary_out and not result["missing_verdicts"]:
                Path(args.summary_out).write_text(
                    render_summary(data["verdicts"], run),  # pyright: ignore[reportUnknownArgumentType]
                    encoding="utf-8",
                )
                result["summary"] = args.summary_out
    # JSONDecodeError and UnicodeDecodeError are ValueErrors
    except (OSError, ValueError, AttributeError) as exc:
        print(f"validate_verdicts: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
