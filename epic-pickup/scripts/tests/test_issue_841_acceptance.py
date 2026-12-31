"""Acceptance tests for #841 (no-PR nodes and halt summaries)."""

from types import SimpleNamespace

import epic_runner
import epic_state

URL = "https://github.com/o/r/pull/{}"


def _deps() -> SimpleNamespace:
    def refuse(*_args: object, **_kwargs: object) -> str:
        raise RuntimeError("no shell")

    return SimpleNamespace(
        run_shell=refuse, drift_run=refuse, runs_dir=".context/no-such-runs"
    )


def _state(tmp_path, order, completed):
    ctx = str(tmp_path)
    epic_state.init(ctx, 1, order)
    for ticket, url in completed.items():
        epic_state.mark_complete(ctx, 1, ticket, f"{ticket}-slug", url)
    return epic_state.load(ctx, 1)


def _summary(state, halted=False) -> str:
    plan = {"epic": 1, "order": state["order"]}
    return epic_runner._summary_text(plan, state, _deps(), "", halted)


def test_ac1_last_node_without_pr_is_listed_done(tmp_path):
    state = _state(tmp_path, [1, 2], {1: URL.format(1), 2: ""})
    text = _summary(state)
    assert "#2 → done (no PR)" in text
    assert "Epic #1 stack complete" in text


def test_ac2_no_pr_node_keeps_next_base(tmp_path):
    state = _state(tmp_path, [1, 2, 3], {1: URL.format(1), 2: ""})
    state["completed"]["2"]["branch"] = state["completed"]["1"]["branch"]
    assert epic_state.resume_base(state, 3) == "1-slug"


def test_ac3_halt_summary_covers_only_completed_nodes(tmp_path):
    state = _state(tmp_path, [1, 2, 3], {1: URL.format(1), 2: URL.format(2)})
    text = _summary(state, halted=True)
    assert "#1" in text and "#2" in text and "#3" not in text
    assert "Epic #1 stack incomplete" in text
