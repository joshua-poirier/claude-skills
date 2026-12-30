import json

from size_check import RATIO, added_lines, is_over, plan_estimate


def _gate(tmp_path, content):
    p = tmp_path / "gate.json"
    p.write_text(content if isinstance(content, str) else json.dumps(content))
    return p


def test_plan_estimate_reads_total(tmp_path):
    assert (
        plan_estimate(
            _gate(tmp_path, {"estimator_failed": False, "estimated_loc_total": 130})
        )
        == 130
    )
    assert plan_estimate(_gate(tmp_path, {"estimated_loc_total": 130})) == 130


def test_plan_estimate_reads_nested_run_log(tmp_path):
    gate = {"estimator_failed": False, "estimated_loc_total": 90}
    assert plan_estimate(_gate(tmp_path, {"detail": {"gate": gate}})) == 90
    failed = {"estimator_failed": True, "estimated_loc_total": 90}
    assert plan_estimate(_gate(tmp_path, {"detail": {"gate": failed}})) is None


def test_plan_estimate_none_when_failed_missing_or_zero(tmp_path):
    cases = [
        {"estimator_failed": True, "estimated_loc_total": 130},
        {"estimator_failed": False, "estimated_loc_total": None},
        {"estimator_failed": False, "estimated_loc_total": 0},
        {"estimator_failed": False, "estimated_loc_total": True},
        {"estimator_failed": False, "estimated_loc_total": 130.0},
        {"estimator_failed": False, "estimated_loc_total": "130"},
        [130],
        "not json",
    ]
    for case in cases:
        assert plan_estimate(_gate(tmp_path, case)) is None
    assert plan_estimate(tmp_path / "missing.json") is None


def test_added_lines_sums_and_skips_binary():
    assert added_lines("10\t2\ta.py\n-\t-\timg.png\n5\t0\tb.py\n") == 15
    assert added_lines("") == 0
    assert added_lines("10\t2\ta.py\n\ngarbage\n5\t0\tb.py\n") == 15


def test_is_over_is_strict():
    assert RATIO == 2
    assert is_over(100, 200) is False
    assert is_over(100, 201) is True
