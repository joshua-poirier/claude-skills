import argparse
import json
import pathlib

from run_metrics import build_record, write_record

REASONS = (
    "meta-critic-unparseable",
    "ledger-failed",
    "agent-dispatch-failed",
    "script-failed",
    "cannot-continue",
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reason", required=True, choices=REASONS)
    parser.add_argument("--root", default=".")
    args = parser.parse_args()

    try:
        run = json.loads(pathlib.Path(".adversarial-review/run.json").read_text())
    except (OSError, ValueError) as exc:
        raise SystemExit(f"abort_record: cannot read run.json: {exc}") from exc
    record = build_record(
        run_id=run["run_id"],
        plugin="adversarial-review",
        mode=run["mode"],
        outcome="incomplete",
        detail={
            "abort_reason": args.reason,
            "base_ref": run["base_ref"],
            "head_sha": run["head_sha"],
        },
    )
    print(write_record(record, root=args.root))


if __name__ == "__main__":
    main()
