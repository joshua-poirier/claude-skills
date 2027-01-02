"""Acceptance criteria for ticket #938."""

from pathlib import Path

import pytest
from pickup_runner import (
    FLAGS,
    LONGEST_PATH,
    MAX_RUN_MINUTES,
    STEP_CAPS,
    max_run_minutes,
)
from test_pickup_runner import (
    P5,
    CopilotShell,
    FakeLaunch,
    cmds,
    copilot_run,
    go,
    go6,
    make_run,
    rec,
)


@pytest.fixture(autouse=True)
def config_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-config"))


def test_c1_flag_accepted() -> None:
    assert "copilot-review" in FLAGS


def test_c2_wait_cap_counts_toward_run_limit() -> None:
    assert STEP_CAPS["copilot_wait"] == 15
    assert ("copilot_wait", 1) in LONGEST_PATH
    without = max_run_minutes({**STEP_CAPS, "copilot_wait": 0})
    assert MAX_RUN_MINUTES - without == 15


def test_c3_c7_pr_number_and_wait_timeouts(tmp_path: Path) -> None:
    copilot_run(tmp_path)
    shell = CopilotShell([])
    go(tmp_path, shell, FakeLaunch(shell))
    view = next(a for a in shell.calls if a[:3] == ["gh", "pr", "view"])
    assert "number" in view[view.index("--json") + 1].split(",")
    wait = next(a for a in shell.calls if a[2:3] == ["wait"])
    assert wait[wait.index("--pr") + 1] == "9"
    assert wait[-2:] == ["--timeout", "900"]
    assert ("wait", 960) in shell.timeouts
    assert ("request", None) in shell.timeouts
    assert ("fetch", None) in shell.timeouts


def test_c4_c6_review_is_first_and_in_order(tmp_path: Path) -> None:
    run_dir = copilot_run(tmp_path)
    shell = CopilotShell([])
    seen: list[list[str]] = []
    _, code, _, launch = go6(
        tmp_path, shell, acceptance={"check": lambda: seen.append(cmds(shell))}
    )
    assert code == 0
    assert seen == [["request", "wait", "fetch"]]
    assert "copilot_triage" not in launch.steps
    steps = rec(run_dir)["runner"]["steps"]
    assert steps["copilot_review"] == "success"
    order = list(steps)
    assert order.index("copilot_review") < order.index("acceptance")


def test_c5_no_flag_no_contact(tmp_path: Path) -> None:
    make_run(tmp_path, P5)
    shell = CopilotShell([])
    _, code, *_ = go6(tmp_path, shell)
    assert code == 0
    assert cmds(shell) == []


@pytest.mark.parametrize("command", ["request", "wait", "fetch"])
def test_c8_problem_warns_and_continues(tmp_path: Path, command: str) -> None:
    run_dir = copilot_run(tmp_path)
    shell = CopilotShell([], {command: {"status": "failed", "reason": "boom"}})
    _, code, _, launch = go6(tmp_path, shell)
    assert code == 0
    assert cmds(shell)[-1] == command
    assert any("copilot review" in w for w in rec(run_dir)["notes"]["warning"])
    assert "acceptance" in launch.steps


@pytest.mark.parametrize("case", ["no-pr", "dirty", "unpushed"])
def test_c9_skip_warns(tmp_path: Path, case: str) -> None:
    run_dir = copilot_run(tmp_path)
    shell = CopilotShell([])
    if case == "no-pr":
        shell.pr_exists = False
    elif case == "dirty":
        key = ("git", "status", "--porcelain", "--untracked-files=no")
        shell.answers[key] = (0, "M  a.py\n")
    else:
        key = ("git", "rev-list", "--count", "HEAD", "--not", "--remotes")
        shell.answers[key] = (0, "1\n")
    go6(tmp_path, shell)
    assert cmds(shell) == []
    warnings = rec(run_dir)["notes"]["warning"]
    assert any("copilot review skipped" in w for w in warnings)


@pytest.mark.parametrize(
    ("head", "expected"),
    [(0, ["wait", "fetch"]), (1, ["request", "wait", "fetch"])],
)
def test_c10_resume_asks_again_only_for_new_head(
    tmp_path: Path, head: int, expected: list[str]
) -> None:
    copilot_run(tmp_path)
    first = CopilotShell([], {"wait": RuntimeError("boom")})
    go6(tmp_path, first)
    second = CopilotShell([])
    second.head = head
    go6(tmp_path, second)
    assert cmds(first) == ["request", "wait"]
    assert cmds(second) == expected
