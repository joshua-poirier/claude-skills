import json

import pytest
from breakdown import decide, load_gate


def _write_gate(tmp_path, names):
    tasks = [{"task": n, "estimated_loc": 50, "files": ["a.py"]} for n in names]
    path = tmp_path / "gate.json"
    path.write_text(
        json.dumps(
            {"threshold": 300, "estimated_loc_total": 50 * len(tasks), "tasks": tasks}
        )
    )
    return str(path)


def test_ac1_verbatim_heading_names_accepted(tmp_path):
    path = _write_gate(tmp_path, ["### Task 1: Foo", "### Task 2: Bar"])
    tasks, threshold, _ = load_gate(path)
    assert threshold == 300
    assert decide(tasks, threshold) == "decompose"


def test_ac2_plain_names_still_accepted(tmp_path):
    tasks, _, _ = load_gate(_write_gate(tmp_path, ["Task 1: Foo", "Task 2: Bar"]))
    assert len(tasks) == 2


def test_ac1_heading_without_task_prefix_rejected(tmp_path):
    with pytest.raises(ValueError):
        load_gate(_write_gate(tmp_path, ["### First", "### Second"]))
