import re
from typing import Any

_URL = re.compile(r"https://github\.com/\S+")


def flag_not_done(rows: list[dict[str, Any]]) -> int:
    """Mark Met outward-action rows without a recorded GitHub URL as Not met."""
    flagged = 0
    for row in rows:
        notes = row.get("notes")
        if (
            row.get("outward") is True
            and row.get("status") == "Met"
            and isinstance(row.get("criterion"), str)
            and isinstance(notes, str)
            and not _URL.search(notes)
        ):
            row["status"] = "Not met"
            row["notes"] = "not done: no URL of the action recorded"
            flagged += 1
    return flagged
