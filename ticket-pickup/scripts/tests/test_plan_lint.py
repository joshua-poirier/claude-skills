import json
import pathlib
import subprocess
import sys

from plan_lint import lint

_FILES = "**Files:**\n- Create: `a.py`\n- Test: `tests/test_a.py`\n"
_RUN = "Run: `pytest -q`\nExpected: PASS.\n"
_COMMIT = '- [ ] **Step 4: Commit**\n\n```bash\ngit commit -m "feat: x"\n```\n'


def _task(
    n: int,
    files: str = _FILES,
    run: str = _RUN,
    commit: str = _COMMIT,
) -> str:
    """Mirror this repo's writing-plans task layout (the canonical shape)."""
    return (
        f"### Task {n}: thing\n\n{files}\n- [ ] **Step 1: Test**\n\n{run}\n{commit}\n"
    )


def _rules(text: str) -> list[str]:
    return [f["rule"] for f in lint(text)["findings"]]


def test_clean_plan_has_no_findings() -> None:
    assert lint(_task(1) + _task(2)) == {"tasks": 2, "findings": []}


def test_files_rule() -> None:
    assert _rules(_task(1, files="**Files:**\n- nothing here\n")) == ["files"]
    assert _rules(_task(1, files="")) == ["files"]


def test_run_rule() -> None:
    assert _rules(_task(1, run="")) == ["run"]


def test_expected_rule() -> None:
    assert _rules(_task(1, run="Run: `pytest -q`\n")) == ["expected"]
    # the second Run: has no Expected: of its own
    assert _rules(_task(1, run=_RUN + "Run: `ls`\n")) == ["expected"]


def test_commit_rule() -> None:
    assert _rules(_task(1, commit="")) == ["commit"]


def test_commit_step_heading_without_git_commit_passes() -> None:
    assert _rules(_task(1, commit="- [ ] **Step 4: Commit**\n")) == []


def test_numbering_gap_and_duplicate() -> None:
    assert _rules(_task(1) + _task(3)) == ["numbering"]
    assert _rules(_task(1) + _task(1)) == ["numbering"]


def test_no_tasks_is_one_numbering_finding() -> None:
    result = lint("# Plan\n\nnothing\n")
    assert result["tasks"] == 0
    assert [f["rule"] for f in result["findings"]] == ["numbering"]
    assert result["findings"][0]["task"] is None


def test_finding_shape() -> None:
    (finding,) = lint(_task(1, run=""))["findings"]
    assert set(finding) == {"task", "rule", "message"}
    assert finding["task"] == 1 and "Task 1" in finding["message"]


def test_trailing_section_is_not_part_of_last_task() -> None:
    plan = _task(1, commit="") + "## Self-review\n\ngit commit later\n"
    assert _rules(plan) == ["commit"]


def test_heading_inside_code_fence_does_not_end_section() -> None:
    commit = '```bash\n# a comment\ngit commit -m "x"\n```\n'
    assert _rules(_task(1, commit=commit)) == []


def test_crlf_is_normalised() -> None:
    assert lint((_task(1) + _task(2)).replace("\n", "\r\n"))["findings"] == []


def test_cli_prints_json_and_unreadable_plan_is_error(tmp_path: pathlib.Path) -> None:
    script = pathlib.Path(__file__).parent.parent / "plan_lint.py"
    plan = tmp_path / "plan.md"
    plan.write_text(_task(1))
    ok = subprocess.run(
        [sys.executable, str(script), str(plan)], capture_output=True, text=True
    )
    assert ok.returncode == 0 and json.loads(ok.stdout) == {"tasks": 1, "findings": []}
    bad = subprocess.run(
        [sys.executable, str(script), str(tmp_path / "missing.md")],
        capture_output=True,
        text=True,
    )
    assert bad.returncode == 0 and "error" in json.loads(bad.stdout)


def _untracked(text: str) -> int:
    by_task: dict[int, set[str]] = {}
    for f in lint(text)["findings"]:
        by_task.setdefault(f["task"], set()).add(f["rule"])
    return sum(1 for rules in by_task.values() if {"files", "commit"} <= rules)


def _bare(n: int) -> str:
    return f"### Task {n}: thing\n\nDo it by hand.\n"


def test_mostly_untracked_plan_exceeds_half() -> None:
    plan = _task(1) + _task(2) + _bare(3) + _bare(4) + _bare(5)
    assert _untracked(plan) == 3 > lint(plan)["tasks"] / 2


def test_one_untracked_task_does_not_exceed_half() -> None:
    plan = "".join(_task(n) for n in range(1, 5)) + _bare(5)
    assert _untracked(plan) == 1 <= lint(plan)["tasks"] / 2


def test_task_missing_only_files_or_only_commit_is_not_untracked() -> None:
    assert _untracked(_task(1, files="") + _task(2, commit="")) == 0


def test_no_tracked_change_plan_counts_one_of_one() -> None:
    plan = "### Task 1: post it\n\nThere is no tracked repo change.\n"
    assert (_untracked(plan), lint(plan)["tasks"]) == (1, 1)
