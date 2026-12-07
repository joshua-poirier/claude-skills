"""ticket-pickup's SKILL.md followed by its phase files in phase order."""

import pathlib

_SKILL_DIR = (
    pathlib.Path(__file__).resolve().parent.parent
    / "ticket-pickup"
    / "skills"
    / "ticket-pickup"
)


def ticket_pickup_text() -> str:
    files = [_SKILL_DIR / "SKILL.md"]
    files += sorted((_SKILL_DIR / "phases").glob("phase-*.md"))
    files.append(_SKILL_DIR / "phases" / "summary.md")
    return "".join(p.read_text(encoding="utf-8") for p in files)
