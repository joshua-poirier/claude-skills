import json
from pathlib import Path

RATIO = 2


def plan_estimate(gate_path: Path) -> int | None:
    try:
        data = json.loads(Path(gate_path).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    detail = data.get("detail")
    gate = detail.get("gate") if isinstance(detail, dict) else None
    if isinstance(gate, dict):
        data = gate
    if data.get("estimator_failed"):
        return None
    total = data.get("estimated_loc_total")
    if isinstance(total, int) and not isinstance(total, bool) and total > 0:
        return total
    return None


def added_lines(numstat: str) -> int:
    # shortcut: insertions only, matching the issue's +N figures;
    # count deletions if under-flagging shows up
    total = 0
    for line in numstat.splitlines():
        first = line.split("\t", 1)[0]
        if "\t" in line and first.isascii() and first.isdigit():
            total += int(first)
    return total


def is_over(estimate: int, diff_loc: int) -> bool:
    return diff_loc > estimate * RATIO
