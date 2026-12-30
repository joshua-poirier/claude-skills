import json
from pathlib import Path

import pytest
import size_check


def test_ac1_ratio_is_two() -> None:
    assert size_check.RATIO == 2


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"estimated_loc_total": 120}, 120),
        ({"estimated_loc_total": 120, "estimator_failed": True}, None),
        ({"estimated_loc_total": 0}, None),
        ({"estimated_loc_total": True}, None),
        ({"estimated_loc_total": 1.5}, None),
        ({"estimated_loc_total": "9"}, None),
        ({}, None),
        ([], None),
        (None, None),
    ],
)
def test_ac2_plan_estimate_validates_value(
    tmp_path: Path, payload: object, expected: int | None
) -> None:
    gate = tmp_path / "gate.json"
    gate.write_text(json.dumps(payload))
    assert size_check.plan_estimate(gate) == expected


def test_ac2_plan_estimate_handles_missing_and_invalid_files(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert size_check.plan_estimate(tmp_path / "missing.json") is None
    assert size_check.plan_estimate(bad) is None


def test_ac3_added_lines_sums_insertions_and_skips_binary() -> None:
    numstat = "10\t2\ta.py\n-\t-\timg.png\n5\t0\tb.py\n"
    assert size_check.added_lines(numstat) == 15


def test_ac4_is_over_is_strict() -> None:
    assert not size_check.is_over(100, 200)
    assert size_check.is_over(100, 201)
