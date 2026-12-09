"""ticket-pickup's SKILL.md followed by its phase files in phase order."""

import pathlib

_SKILL_DIR = (
    pathlib.Path(__file__).resolve().parent.parent
    / "ticket-pickup"
    / "skills"
    / "ticket-pickup"
)
RUNNER = (_SKILL_DIR.parents[1] / "scripts" / "pickup_runner.py").read_text(
    encoding="utf-8"
)


def runner_def(name: str) -> str:
    return RUNNER.split(f"\ndef {name}(")[1].split("\ndef ")[0]


def ticket_pickup_text() -> str:
    files = [_SKILL_DIR / "SKILL.md"]
    files += sorted((_SKILL_DIR / "phases").glob("*.md"))
    return "".join(p.read_text(encoding="utf-8") for p in files)
