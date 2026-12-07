"""ticket-pickup's SKILL.md with its phase files spliced in."""

import pathlib
import re

_SKILL_DIR = (
    pathlib.Path(__file__).resolve().parent.parent
    / "ticket-pickup"
    / "skills"
    / "ticket-pickup"
)


def ticket_pickup_text() -> str:
    skill = (_SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    files = sorted((_SKILL_DIR / "phases").glob("phase-*.md"))
    files.append(_SKILL_DIR / "phases" / "summary.md")
    phases = "".join(p.read_text(encoding="utf-8") for p in files)
    match = re.search(r"\n## Phase [0-9]", skill)
    if match is None:
        return skill + phases
    return skill[: match.start() + 1] + phases + skill[match.start() + 1 :]
