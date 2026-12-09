"""Acceptance tests for #578 (SKILL.md Steps 4-5 driven by epic_node.py)."""

import inspect
import pathlib

import epic_runner

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent / "skills" / "epic-pickup" / "SKILL.md"
).read_text()


def test_rm_rf_context_cleanup_appears_at_most_once() -> None:
    # `grep -c 'rm -rf .context/epic-pickup' SKILL.md` is at most 1
    lines = [ln for ln in SKILL_MD.splitlines() if "rm -rf .context/epic-pickup" in ln]
    assert len(lines) <= 1


def test_no_gh_issue_develop() -> None:
    # `grep -c 'gh issue develop' SKILL.md` prints 0
    assert "gh issue develop" not in SKILL_MD


def test_skill_references_epic_node_subcommands() -> None:
    # epic_runner.py calls epic_node's lock, capability, prepare, baseline,
    # confirm and unlock
    source = inspect.getsource(epic_runner)
    for sub in ("lock", "capability", "prepare", "baseline", "confirm", "unlock"):
        assert f"epic_node.{sub}(" in source, sub


def test_steps_4_and_5_at_most_110_lines() -> None:
    # `## Step 4` up to `## After the runner finishes` is at most 40 lines
    start = SKILL_MD.index("## Step 4 — Launch the runner")
    end = SKILL_MD.index("## After the runner finishes")
    assert len(SKILL_MD[start:end].splitlines()) <= 40


def test_skill_md_at_least_200_lines_shorter_than_612() -> None:
    # SKILL.md is at least 200 lines shorter than before (612 lines)
    assert len(SKILL_MD.splitlines()) <= 412
