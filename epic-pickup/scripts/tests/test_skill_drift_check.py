"""Regression guard for issue #499: a stacked epic can conflict with main
while every PR shows CLEAN (GitHub compares each PR only against its own
base). The check logic moved to `drift_check.py` (tested in
test_drift_check.py); these static checks pin that SKILL.md's "Drift check
against main" section stays wired into Step 4 and Step 6 and points at it."""

import pathlib

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent / "skills" / "epic-pickup" / "SKILL.md"
).read_text()

HEADING = "## Drift check against main"
SECTION = SKILL_MD[SKILL_MD.index(HEADING) :].split("\n## ")[0]


def test_section_wired_into_step4_and_step6() -> None:
    step4 = SKILL_MD[SKILL_MD.index("## Step 4") : SKILL_MD.index("## Step 5")]
    step6 = SKILL_MD[SKILL_MD.index("## Step 6") : SKILL_MD.index(HEADING)]
    assert "Drift check against main" in step4
    assert "Drift check against main" in step6


def test_section_calls_script() -> None:
    assert "drift_check.py" in SECTION


def test_merge_tree_logic_not_in_skill() -> None:
    assert "merge-tree" not in SKILL_MD


def test_section_is_short() -> None:
    assert len(SECTION.rstrip("\n").splitlines()) <= 15


def test_cascade_paragraph_kept() -> None:
    assert "It is opt-in: print it, never run it." in SECTION
