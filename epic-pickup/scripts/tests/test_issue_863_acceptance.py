"""Acceptance tests for #863: oversized nodes in the epic stack summary."""

import epic_state
import pytest
from test_epic_runner import CTX, env  # noqa: F401
from test_epic_runner_finish import SUMMARY, FinishShell, finish, ready

pytestmark = pytest.mark.usefixtures("env")


def test_ac1_size_stored_only_when_given():
    epic_state.init(CTX, 621, [631, 632])
    size = {"estimate_loc": 130, "diff_loc": 338}
    epic_state.mark_complete(CTX, 621, 631, "b1", "u1", size=size)
    epic_state.mark_complete(CTX, 621, 632, "b2", "u2")
    done = epic_state.load(CTX, 621)["completed"]
    assert done["631"] == {"branch": "b1", "pr_url": "u1", "size": size}
    assert done["632"] == {"branch": "b2", "pr_url": "u2"}


def test_ac3_summary_lists_oversized_nodes_in_order():
    ready(order=(631, 632))
    state = epic_state.load(CTX, 621)
    state["completed"]["631"]["size"] = {"estimate_loc": 100, "diff_loc": 300}
    state["completed"]["632"]["size"] = {"estimate_loc": 50, "diff_loc": 120}
    epic_state.save(CTX, 621, state)
    finish(FinishShell())
    text = SUMMARY.read_text()
    assert "Oversized nodes (final diff > 2x plan estimate):\n" in text
    first = text.index("- #631: +300 LOC vs plan estimate 100\n")
    assert first < text.index("- #632: +120 LOC vs plan estimate 50\n")


def test_ac3_summary_omits_part_without_size():
    ready(order=(631, 632))
    finish(FinishShell())
    assert "Oversized" not in SUMMARY.read_text()
