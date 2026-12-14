"""Write the adversarial-review run-metrics record for a finished run.

Reads .adversarial-review/{run,session,ledger}.json from the working directory;
--root locates the adversarial-review-log directory, default the working directory.
"""

import argparse
import json
import pathlib
import sys
from typing import Any

from run_metrics import (
    build_record,
    count_guidance_sections,
    load_guidance_slugs,
    write_record,
)

STATE = pathlib.Path(".adversarial-review")
STATUSES = ("accepted", "modified", "rejected", "deferred", "resolved", "withdrawn")
DERIVED = (
    "base_ref",
    "head_sha",
    "max_rounds",
    "reviewers_configured",
    "issue_counts",
    "guidance_sections",
)
GUIDANCE = pathlib.Path(__file__).parent.parent / "references" / "guidance-sections.md"


def _issue_counts(ledger: list[dict[str, Any]]) -> dict[str, Any]:
    status = [entry["status"] for entry in ledger]
    return {
        "total": len(ledger),
        "open": status.count("open"),
        "by_status": {s: status.count(s) for s in STATUSES},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".")
    args = parser.parse_args(argv)
    try:
        run = json.loads((STATE / "run.json").read_text())
        session = json.loads((STATE / "session.json").read_text())
        outcome = session.pop("outcome")
        ledger_path = STATE / "ledger.json"
        if ledger_path.exists():
            ledger = json.loads(ledger_path.read_text())
        elif outcome.startswith("converged-"):
            raise ValueError("ledger.json is missing; a converged run must have one")
        else:
            ledger = []
        warnings = [f"dropped session key {k}" for k in DERIVED if k in session]
        detail: dict[str, Any] = {
            "base_ref": run["base_ref"],
            "head_sha": run["head_sha"],
            "rounds_run": run["current_round"],
            "max_rounds": run["max_rounds"],
            "reviewers_configured": run["reviewers"],
            "issue_counts": _issue_counts(ledger),
            "post_implementation_review": {
                "enabled": run["post_implementation_review"],
                "runs": [],
            },
        }
        detail.update({k: v for k, v in session.items() if k not in DERIVED})
        try:
            detail["guidance_sections"] = count_guidance_sections(
                ledger, load_guidance_slugs(GUIDANCE)
            )
        except (OSError, ValueError) as exc:
            warnings.append(f"guidance_sections omitted: {exc}")
        record = build_record(
            run_id=run["run_id"],
            plugin="adversarial-review",
            mode=run["mode"],
            outcome=outcome,
            detail=detail,
        )
        path = write_record(record, root=args.root)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"emit_metrics: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"path": path, **({"warnings": warnings} if warnings else {})}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
