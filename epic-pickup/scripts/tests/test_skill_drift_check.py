"""Regression guard for issue #499: a stacked epic can conflict with main
while every PR shows CLEAN (GitHub compares each PR only against its own
base). The check logic lives in `drift_check.py` (tested in
test_drift_check.py); these static checks pin that epic_runner.py runs it on
resume and at the stack finish, and that SKILL.md keeps the cascade note."""

import inspect
import pathlib

import epic_runner

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent / "skills" / "epic-pickup" / "SKILL.md"
).read_text()
AFTER = SKILL_MD[SKILL_MD.index("## After the runner finishes") :]


def test_section_wired_into_step4_and_step6() -> None:
    assert "drift_check.check(" in inspect.getsource(epic_runner._loop)
    assert "drift_check.check(" in inspect.getsource(epic_runner._summary_text)


def test_section_calls_script() -> None:
    assert "import drift_check" in inspect.getsource(epic_runner)


def test_merge_tree_logic_not_in_skill() -> None:
    assert "merge-tree" not in SKILL_MD


def test_section_is_short() -> None:
    assert len(AFTER.rstrip("\n").splitlines()) <= 60


def test_cascade_paragraph_kept() -> None:
    assert "merge `origin/main` into the bottom branch" in epic_runner._CASCADE
    assert "It is opt-in: print it, never run it." in SKILL_MD
