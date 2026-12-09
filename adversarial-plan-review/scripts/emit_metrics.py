"""Build and write the adversarial-plan-review run-metrics record."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from run_metrics import build_record, write_record

_SEVERITIES = ("critical", "high", "medium", "low", "info")
_VERDICTS = ("accepted", "modified", "rejected", "deferred")


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _issue_counts(outcome: str, state_dir: Path, warnings: list[str]) -> dict[str, Any]:
    ledger: list[dict[str, Any]] = []
    if outcome in ("dry-run", "revised"):
        ledger = _load(state_dir / "ledger.json")
        if not isinstance(ledger, list):  # pyright: ignore[reportUnnecessaryIsInstance]
            raise ValueError("ledger.json must be a JSON array")
        known = [r for r in ledger if r["severity"] in _SEVERITIES]
        if len(known) < len(ledger):
            n = len(ledger) - len(known)
            warnings.append(
                f"unknown: {n} ledger issue(s) with unknown severity skipped"
            )
        ledger = known
    by_severity = {s: sum(r["severity"] == s for r in ledger) for s in _SEVERITIES}
    return {"total": len(ledger), "by_severity": by_severity}


def _verdict_counts(state_dir: Path, warnings: list[str]) -> dict[str, int]:
    path = state_dir / "verdicts-for-validation.json"
    if not path.exists():
        path = state_dir / "verdicts-round-1.json"
    verdicts: Any = _load(path)["verdicts"] if path.exists() else []
    if not isinstance(verdicts, list):
        raise ValueError(f"{path.name}: verdicts must be a list")
    seen = [v.get("verdict") for v in verdicts if isinstance(v, dict)]  # pyright: ignore[reportUnknownMemberType,reportUnknownVariableType]
    counts = {b: seen.count(b) for b in _VERDICTS}  # pyright: ignore[reportUnknownArgumentType]
    if (unknown := len(seen) - sum(counts.values())) > 0:
        warnings.append(f"unknown: {unknown} verdict(s) with unknown value skipped")
    return counts


def _validation(state_dir: Path, warnings: list[str]) -> tuple[list[Any], Any]:
    try:
        data = _load(state_dir / "validation.json")
        detail, unsupported = data["verdict_detail"], data["unsupported_rejections"]
    except (OSError, ValueError, KeyError, TypeError):
        return [], None
    if not isinstance(detail, list):
        warnings.append(
            "validation.json verdict_detail is not a list; treated as absent"
        )
        return [], None
    return detail, unsupported  # pyright: ignore[reportUnknownVariableType]


def _repo_relative(plan_path: str, root: Path) -> str:
    plan = (root / plan_path).resolve()
    try:
        return plan.relative_to(root.resolve()).as_posix()
    except ValueError:
        return plan.name


def build_detail(
    session: dict[str, Any], state_dir: Path, root: Path, warnings: list[str]
) -> tuple[str, str, dict[str, Any]]:
    run = _load(state_dir / "run.json")
    outcome = session["outcome"]
    revised = outcome == "revised"
    verdict_detail, unsupported = (
        _validation(state_dir, warnings) if revised else ([], 0)
    )
    detail: dict[str, Any] = {
        "plan_path": _repo_relative(run["plan_path"], root),
        "reviewers_configured": run["reviewers"],
        "skipped_reviewers": session["skipped_reviewers"],
        "triage_findings": session["triage_findings"],
        "agent_dispatches": session["agent_dispatches"],
        "issue_counts": _issue_counts(outcome, state_dir, warnings),
        "verdicts": _verdict_counts(state_dir, warnings) if revised else None,
        "verdict_detail": verdict_detail,
        "unsupported_rejections": unsupported,
        "gate": session["gate"],
        "models_resolved": run["models_resolved"],
        "config_warnings": session["config_warnings"],
        "models_resolution_source": session["models_resolution_source"],
    }
    for key in ("violated_agent", "integrity_reasons"):
        if key in session:
            detail[key] = session[key]
    return run["run_id"], run["mode"], detail


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", required=True)
    ap.add_argument("--state-dir", default=".adversarial-plan-review")
    args = ap.parse_args(argv)
    try:
        session = json.load(sys.stdin)
        root = Path(args.root)
        warnings: list[str] = []
        run_id, mode, detail = build_detail(
            session, root / args.state_dir, root, warnings
        )
        rec = build_record(
            run_id=run_id,
            plugin="adversarial-plan-review",
            mode=mode,
            outcome=session["outcome"],
            detail=detail,
        )
        path = write_record(rec, root=args.root)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"emit_metrics: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"path": path, **({"warnings": warnings} if warnings else {})}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
