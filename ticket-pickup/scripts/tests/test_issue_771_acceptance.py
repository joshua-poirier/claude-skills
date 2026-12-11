"""Acceptance tests for ticket #771."""

from pathlib import Path

import pytest
from test_pickup_runner import (
    P3,
    FakeLaunch,
    FakeShell,
    config_dir,  # noqa: F401
    go,
    make_run,
    rec,
)

pytestmark = pytest.mark.usefixtures("config_dir")

STATUS = ("git", "status", "--porcelain", "--untracked-files=no")
DIRTY = "docs/reference-sources/ourairports.md"


def _dirty_during(shell: FakeShell, step: str) -> FakeLaunch:
    def edit() -> None:
        shell.answers[STATUS] = (0, f" M {DIRTY}\n")

    return FakeLaunch(shell, {step: {"check": edit}})


def test_uncommitted_review_fix_halts_phase4_naming_the_path(tmp_path: Path) -> None:
    """A Phase 4 run that leaves tracked changes uncommitted does not pass
    `_review_ok`; the halt names the dirty paths."""
    run_dir = make_run(tmp_path, P3)
    shell = FakeShell()
    launch = _dirty_during(shell, "adversarial_review")

    result, code = go(tmp_path, shell, launch)

    assert code != 0
    assert result["status"] == "halted"
    assert DIRTY in result["hint"]
    assert rec(run_dir)["phase_state"].get("phase4") != "success"
    assert launch.steps == ["adversarial_review"]


def test_node_with_dirty_tracked_file_is_not_marked_done(tmp_path: Path) -> None:
    """A node is not marked done while tracked files in the tree are dirty."""
    run_dir = make_run(tmp_path, P3)
    shell = FakeShell()

    result, code = go(tmp_path, shell, _dirty_during(shell, "acceptance"))

    assert code != 0
    assert result["status"] == "halted"
    assert DIRTY in result["hint"]
    assert rec(run_dir)["runner"]["state"] != "done"


def test_node_with_clean_tree_is_marked_done(tmp_path: Path) -> None:
    """A node is not marked done while tracked files in the tree are dirty."""
    run_dir = make_run(tmp_path, P3)
    shell = FakeShell()

    result, code = go(tmp_path, shell, FakeLaunch(shell))

    assert (code, result["status"]) == (0, "done")
    assert rec(run_dir)["runner"]["state"] == "done"
