import json
from pathlib import Path
from typing import Any

import epic_runner

STATE_ORDER = [631, 641, 642, 633]


def _state() -> dict[str, Any]:
    return {
        "order": STATE_ORDER,
        "splits": {"632": [641, 642]},
        "completed": {"631": {}},
    }


def _halt(tmp_path: Path, order: list[int]) -> tuple[Any, list[int]]:
    plan_file = tmp_path / "plan.json"
    plan = {"epic": 621, "repo": "o/r", "order": order}
    plan_file.write_text(json.dumps(plan))
    result = epic_runner._order_halt(str(tmp_path), plan, _state(), str(plan_file))
    return result, json.loads(plan_file.read_text())["order"]


def test_ac1_resumes_when_dag_dropped_a_completed_node(tmp_path: Path) -> None:
    result, written = _halt(tmp_path, [632, 633])
    assert result is None
    assert written == STATE_ORDER


def test_ac1_resumes_when_plan_only_lacks_recorded_splits(tmp_path: Path) -> None:
    result, written = _halt(tmp_path, [631, 632, 633])
    assert result is None
    assert written == STATE_ORDER


def test_ac1_still_halts_when_a_pending_node_is_missing(tmp_path: Path) -> None:
    result, written = _halt(tmp_path, [631, 632])
    assert result is not None
    assert result[0]["reason"] == "order-changed"
    assert written == [631, 632]
