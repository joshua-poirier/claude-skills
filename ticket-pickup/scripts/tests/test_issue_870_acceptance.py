from breakdown import TaskEstimate, decide, fold_zero_loc


def _tasks(*locs: int) -> list[TaskEstimate]:
    return [
        {"task": f"Task {i + 1}", "estimated_loc": n, "files": []}
        for i, n in enumerate(locs)
    ]


def test_ac2_trailing_zero_loc_task_joins_previous_group() -> None:
    """AC2: a verification-only task never gets its own issue."""
    assert fold_zero_loc(_tasks(10, 20, 0)) == [[0], [1, 2]]


def test_ac2_leading_zero_loc_task_joins_next_group() -> None:
    """AC2: a leading zero-LOC task prepends to the next code task."""
    assert fold_zero_loc(_tasks(0, 10, 20)) == [[0, 1], [2]]


def test_ac2_all_zero_plan_is_single_group() -> None:
    """AC2: an all-zero plan yields one group."""
    assert fold_zero_loc(_tasks(0, 0)) == [[0, 1]]


def test_ac2_single_real_task_overrides_instead_of_splitting() -> None:
    """AC2: one code task plus verification is not split."""
    assert decide(_tasks(10, 0), threshold=100) == "override"


def test_ac2_two_real_tasks_plus_verification_decompose() -> None:
    """AC2: folding leaves every group with a code change."""
    tasks = _tasks(10, 20, 0)
    groups = fold_zero_loc(tasks)
    assert decide(tasks, threshold=100) == "decompose"
    assert all(any(tasks[i]["estimated_loc"] > 0 for i in g) for g in groups)
