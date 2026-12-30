import json
import pathlib

import pytest
from epic_state import (
    init,
    load,
    main,
    mark_complete,
    next_node,
    replace_node,
    resume_base,
    state_path,
)


def test_state_path_is_namespaced_by_epic(tmp_path: pathlib.Path) -> None:
    assert state_path(str(tmp_path), 427) == tmp_path / "epic-pickup" / "epic-427.json"


def test_load_returns_none_when_no_state_file(tmp_path: pathlib.Path) -> None:
    assert load(str(tmp_path), 427) is None


def test_load_raises_on_corrupt_state_file(tmp_path: pathlib.Path) -> None:
    path = state_path(str(tmp_path), 427)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not valid json")
    with pytest.raises(RuntimeError, match="corrupt epic-pickup state"):
        load(str(tmp_path), 427)


def test_init_writes_and_returns_state(tmp_path: pathlib.Path) -> None:
    state = init(str(tmp_path), 427, [10, 11, 12])
    assert state == {"epic": 427, "order": [10, 11, 12], "completed": {}}
    assert load(str(tmp_path), 427) == state


def test_init_raises_when_state_already_exists(tmp_path: pathlib.Path) -> None:
    init(str(tmp_path), 427, [10, 11])
    mark_complete(str(tmp_path), 427, 10, branch="b1", pr_url="u1")
    with pytest.raises(RuntimeError, match="already exists"):
        init(str(tmp_path), 427, [10, 11, 12])


def test_mark_complete_records_branch(tmp_path: pathlib.Path) -> None:
    init(str(tmp_path), 427, [10, 11])
    state = mark_complete(
        str(tmp_path),
        427,
        10,
        branch="epic-427/ticket-10",
        pr_url="https://github.com/x/y/pull/1",
    )
    assert state["completed"]["10"] == {
        "branch": "epic-427/ticket-10",
        "pr_url": "https://github.com/x/y/pull/1",
    }
    assert load(str(tmp_path), 427) == state


def test_mark_complete_raises_when_not_initialised(tmp_path: pathlib.Path) -> None:
    with pytest.raises(RuntimeError, match="no epic-pickup state"):
        mark_complete(str(tmp_path), 427, 10, branch="b", pr_url="u")


def test_mark_complete_raises_when_ticket_not_in_order(tmp_path: pathlib.Path) -> None:
    init(str(tmp_path), 427, [10, 11])
    with pytest.raises(ValueError, match="not in epic"):
        mark_complete(str(tmp_path), 427, 999, branch="b", pr_url="u")


def test_next_node_returns_first_incomplete_ticket(tmp_path: pathlib.Path) -> None:
    init(str(tmp_path), 427, [10, 11, 12])
    mark_complete(str(tmp_path), 427, 10, branch="b1", pr_url="u1")
    state = load(str(tmp_path), 427)
    assert state is not None
    assert next_node(state) == 11


def test_next_node_returns_none_when_all_complete(tmp_path: pathlib.Path) -> None:
    init(str(tmp_path), 427, [10])
    mark_complete(str(tmp_path), 427, 10, branch="b1", pr_url="u1")
    state = load(str(tmp_path), 427)
    assert state is not None
    assert next_node(state) is None


def test_resume_base_is_main_for_first_node(tmp_path: pathlib.Path) -> None:
    state = init(str(tmp_path), 427, [10, 11])
    assert resume_base(state, 10) == "main"


def test_resume_base_is_previous_nodes_branch(tmp_path: pathlib.Path) -> None:
    init(str(tmp_path), 427, [10, 11])
    mark_complete(str(tmp_path), 427, 10, branch="epic-427/ticket-10", pr_url="u")
    state = load(str(tmp_path), 427)
    assert state is not None
    assert resume_base(state, 11) == "epic-427/ticket-10"


def test_resume_base_raises_when_predecessor_not_completed(
    tmp_path: pathlib.Path,
) -> None:
    state = init(str(tmp_path), 427, [10, 11])
    with pytest.raises(ValueError, match="cannot be resumed until"):
        resume_base(state, 11)


def test_save_is_atomic_no_partial_file_on_crash(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mirrors ticket-pickup/scripts/run_state.py's atomic-write pattern:
    a crash mid-write must never leave a truncated/corrupt state file,
    since that would break resume for exactly the crash scenario resume
    exists to handle."""
    init(str(tmp_path), 427, [10])
    path = state_path(str(tmp_path), 427)
    original = path.read_text()

    def broken_replace(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    import epic_state as mod

    monkeypatch.setattr(mod.os, "replace", broken_replace)
    with pytest.raises(OSError):
        mark_complete(str(tmp_path), 427, 10, branch="b", pr_url="u")
    assert path.read_text() == original
    assert json.loads(original)["completed"] == {}


def test_cli_init_prints_one_json_line(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = main(
        ["--context-dir", str(tmp_path), "--epic", "427", "init", "--order", "10,11"]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1
    assert json.loads(out) == {"epic": 427, "order": [10, 11], "completed": {}}


def test_cli_mark_complete_and_next_node(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["--context-dir", str(tmp_path), "--epic", "427", "init", "--order", "10,11"])
    capsys.readouterr()
    rc = main(
        [
            "--context-dir",
            str(tmp_path),
            "--epic",
            "427",
            "mark-complete",
            "--ticket",
            "10",
            "--branch",
            "b1",
            "--pr-url",
            "u1",
        ]
    )
    assert rc == 0
    capsys.readouterr()
    rc = main(["--context-dir", str(tmp_path), "--epic", "427", "next-node"])
    assert rc == 0
    out = capsys.readouterr().out
    assert json.loads(out) == {"next_node": 11}


def test_cli_resume_base(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["--context-dir", str(tmp_path), "--epic", "427", "init", "--order", "10,11"])
    main(
        [
            "--context-dir",
            str(tmp_path),
            "--epic",
            "427",
            "mark-complete",
            "--ticket",
            "10",
            "--branch",
            "epic-427/ticket-10",
            "--pr-url",
            "u",
        ]
    )
    capsys.readouterr()
    rc = main(["--context-dir", str(tmp_path), "--epic", "427", "resume-base"])
    assert rc == 0
    out = capsys.readouterr().out
    assert json.loads(out) == {"ticket": 11, "base": "epic-427/ticket-10"}


def test_cli_mark_complete_before_init_prints_one_json_error_line(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = main(
        [
            "--context-dir",
            str(tmp_path),
            "--epic",
            "427",
            "mark-complete",
            "--ticket",
            "10",
            "--branch",
            "b",
            "--pr-url",
            "u",
        ]
    )
    assert rc == 1
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1
    assert "error" in json.loads(out)


def test_cli_catches_domain_exceptions_as_one_json_error_line(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = main(
        [
            "--context-dir",
            str(tmp_path),
            "--epic",
            "427",
            "init",
            "--order",
            "not-a-number",
        ]
    )
    assert rc == 1
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1
    assert "error" in json.loads(out)


def _split_state(tmp_path: pathlib.Path) -> str:
    ctx = str(tmp_path)
    init(ctx, 778, [10, 20, 30])
    mark_complete(ctx, 778, 10, "10-a", "https://x/pull/10")
    return ctx


def test_replace_node_swaps_in_place_and_persists(tmp_path: pathlib.Path) -> None:
    ctx = _split_state(tmp_path)
    state = replace_node(ctx, 778, 20, [21, 22])
    assert state["order"] == [10, 21, 22, 30]
    assert state["splits"] == {"20": [21, 22]}
    assert load(ctx, 778) == state
    assert next_node(state) == 21


def test_replace_node_saves_the_estimate_only_when_given(
    tmp_path: pathlib.Path,
) -> None:
    ctx = _split_state(tmp_path)
    est = {"estimate_loc": 415, "threshold": 300}
    state = replace_node(ctx, 778, 20, [21, 22], est)
    assert state["split_estimates"] == {"20": est}
    assert load(ctx, 778) == state
    assert "split_estimates" not in replace_node(
        _split_state(tmp_path / "b"), 778, 20, [21, 22]
    )


def test_replace_node_repeat_with_same_subs_is_a_noop(tmp_path: pathlib.Path) -> None:
    ctx = _split_state(tmp_path)
    first = replace_node(ctx, 778, 20, [21, 22])
    assert replace_node(ctx, 778, 20, [21, 22]) == first


@pytest.mark.parametrize(
    ("ticket", "subs"),
    [
        (99, [21]),
        (10, [21]),
        (20, []),
        (20, [21, 21]),
        (20, [30]),
        (20, [20]),
    ],
    ids=["not-in-order", "completed", "empty", "repeated", "already-in-order", "self"],
)
def test_replace_node_rejects_bad_input(
    tmp_path: pathlib.Path, ticket: int, subs: list[int]
) -> None:
    ctx = _split_state(tmp_path)
    before = load(ctx, 778)
    with pytest.raises(ValueError):
        replace_node(ctx, 778, ticket, subs)
    assert load(ctx, 778) == before


def test_replace_node_rejects_a_previously_split_ticket_as_sub(
    tmp_path: pathlib.Path,
) -> None:
    ctx = _split_state(tmp_path)
    replace_node(ctx, 778, 20, [21, 22])
    before = load(ctx, 778)
    with pytest.raises(ValueError):
        replace_node(ctx, 778, 21, [20])
    assert load(ctx, 778) == before


def test_replace_node_without_state_raises(tmp_path: pathlib.Path) -> None:
    with pytest.raises(RuntimeError, match="no epic-pickup state"):
        replace_node(str(tmp_path), 778, 20, [21])


def test_mark_complete_stores_size(tmp_path: pathlib.Path) -> None:
    init(str(tmp_path), 427, [10, 11])
    state = mark_complete(
        str(tmp_path),
        427,
        10,
        branch="b",
        pr_url="u",
        size={"estimate_loc": 130, "diff_loc": 338},
    )
    assert state["completed"]["10"] == {
        "branch": "b",
        "pr_url": "u",
        "size": {"estimate_loc": 130, "diff_loc": 338},
    }


def test_mark_complete_without_size_is_unchanged(tmp_path: pathlib.Path) -> None:
    init(str(tmp_path), 427, [10, 11])
    state = mark_complete(str(tmp_path), 427, 10, branch="b", pr_url="u")
    assert state["completed"]["10"] == {"branch": "b", "pr_url": "u"}


def test_no_pr_node_round_trips_and_advances(tmp_path: pathlib.Path) -> None:
    init(str(tmp_path), 9, [1, 2, 3])
    mark_complete(str(tmp_path), 9, 1, "main", "")
    state = load(str(tmp_path), 9)
    assert state["completed"]["1"] == {"branch": "main", "pr_url": ""}
    assert next_node(state) == 2
    assert resume_base(state, 2) == "main"
