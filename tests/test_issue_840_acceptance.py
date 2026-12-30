from __future__ import annotations

from pathlib import Path

PICKUP = (
    Path(__file__).resolve().parent.parent
    / "backlog"
    / "skills"
    / "backlog-pickup"
    / "SKILL.md"
)


def _section(start: str, end: str | None = None) -> str:
    text = PICKUP.read_text(encoding="utf-8").split(start, 1)[1]
    if end:
        text = text.split(end, 1)[0]
    return " ".join(text.split())


def test_ac1_open_pr_without_runner_is_unreviewed_and_kept() -> None:
    step5 = _section("## Step 5", "\n## ")
    assert "`state` null" in step5
    assert "| `pr-unreviewed` | keep |" in step5
    assert step5.index("| `pr-unreviewed` |") < step5.index("| `pr-open` |")


def test_ac2_summary_counts_pr_unreviewed_separately() -> None:
    step6 = _section("## Step 6", "\n## ")
    assert "<pr-unreviewed> PRs unreviewed" in step6
    assert "<pr-open> PRs open" in step6
