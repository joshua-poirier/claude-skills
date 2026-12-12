import json

import pytest
from gate import evaluate_gate, evaluate_skip, main


def test_below_threshold_does_not_gate() -> None:
    result = evaluate_gate(estimated_loc=199, threshold=200, allow_large=False)
    assert result == {"gated": False, "overridden": False}


def test_at_threshold_gates() -> None:
    result = evaluate_gate(estimated_loc=200, threshold=200, allow_large=False)
    assert result == {"gated": True, "overridden": False}


def test_above_threshold_gates() -> None:
    result = evaluate_gate(estimated_loc=201, threshold=200, allow_large=False)
    assert result == {"gated": True, "overridden": False}


def test_allow_large_bypasses_gate_and_is_marked_overridden() -> None:
    result = evaluate_gate(estimated_loc=250, threshold=200, allow_large=True)
    assert result == {"gated": False, "overridden": True}


def test_allow_large_below_threshold_is_not_overridden() -> None:
    result = evaluate_gate(estimated_loc=100, threshold=200, allow_large=True)
    assert result == {"gated": False, "overridden": False}


def test_custom_threshold_is_honored() -> None:
    result = evaluate_gate(estimated_loc=150, threshold=100, allow_large=False)
    assert result == {"gated": True, "overridden": False}


def test_estimator_failure_is_fail_open() -> None:
    result = evaluate_gate(
        estimated_loc=None, threshold=200, allow_large=False, estimator_failed=True
    )
    assert result == {"gated": False, "overridden": False}


def test_estimator_failure_ignores_allow_large() -> None:
    result = evaluate_gate(
        estimated_loc=None, threshold=200, allow_large=True, estimator_failed=True
    )
    assert result == {"gated": False, "overridden": False}


def test_default_threshold_is_300() -> None:
    """gate.py is the single source of truth for the shipped threshold."""
    assert evaluate_gate(estimated_loc=300, allow_large=False)["gated"] is True
    assert evaluate_gate(estimated_loc=299, allow_large=False)["gated"] is False


@pytest.mark.parametrize(
    ("loc", "below", "gated", "allow_large", "expected"),
    [
        (40, 60, False, False, True),  # fires below the threshold
        (59, 60, False, False, True),
        (60, 60, False, False, False),  # not at the threshold
        (61, 60, False, False, False),
        (40, 60, False, True, False),  # --allow-large disables the skip
        (40, 60, True, False, False),  # gated plans never skip
        (40, None, False, False, False),  # flag absent
        (None, 60, False, False, False),  # estimator failure: fail toward review
        (0, 60, False, False, False),  # degenerate estimate is not a success
    ],
)
def test_evaluate_skip(
    loc: int | None,
    below: int | None,
    gated: bool,
    allow_large: bool,
    expected: bool,
) -> None:
    result = evaluate_skip(
        estimated_loc=loc, skip_below=below, gated=gated, allow_large=allow_large
    )
    assert result is expected


BIG = {
    "estimated_loc_total": 340,
    "tasks": [
        {"task": "Task 1: a", "estimated_loc": 40, "files": ["a.py"]},
        {"task": "Task 2: b", "estimated_loc": 300, "files": ["b.py"]},
    ],
}


def _single(loc: int) -> dict:
    return {
        "estimated_loc_total": loc,
        "tasks": [{"task": "Task 1: a", "estimated_loc": loc, "files": ["a.py"]}],
    }


def _run(tmp_path, capsys, estimate, *args):
    est = tmp_path / "estimate.json"
    est.write_text(estimate if isinstance(estimate, str) else json.dumps(estimate))
    out = tmp_path / "sub" / "gate.json"
    assert main(["--estimate-file", str(est), "--out", str(out), *args]) == 0
    return json.loads(capsys.readouterr().out), json.loads(out.read_text())


def test_cli_gated(tmp_path, capsys) -> None:
    printed, _ = _run(tmp_path, capsys, BIG, "--allow-large", "false")
    assert printed["gated"] is True
    assert printed["overridden"] is False
    assert printed["skipped"] is False
    assert printed["estimator_failed"] is False
    assert printed["threshold"] == 300
    assert printed["estimated_loc_total"] == 340


def test_cli_overridden(tmp_path, capsys) -> None:
    printed, _ = _run(tmp_path, capsys, BIG, "--allow-large", "true")
    assert printed["gated"] is False
    assert printed["overridden"] is True


def test_cli_skipped(tmp_path, capsys) -> None:
    printed, _ = _run(
        tmp_path, capsys, _single(40), "--allow-large", "false", "--skip-below", "60"
    )
    assert printed["skipped"] is True
    assert printed["gated"] is False


def test_cli_proceed(tmp_path, capsys) -> None:
    printed, _ = _run(tmp_path, capsys, _single(100), "--allow-large", "false")
    assert (printed["gated"], printed["overridden"], printed["skipped"]) == (
        False,
        False,
        False,
    )
    assert printed["estimator_failed"] is False


def test_cli_sum_mismatch_fails_open(tmp_path, capsys) -> None:
    printed, _ = _run(
        tmp_path, capsys, {**BIG, "estimated_loc_total": 999}, "--allow-large", "false"
    )
    assert printed["estimator_failed"] is True
    assert (printed["gated"], printed["overridden"], printed["skipped"]) == (
        False,
        False,
        False,
    )
    assert printed["estimated_loc_total"] is None
    assert printed["tasks"] == []


def test_cli_unreadable_file_fails_open(tmp_path, capsys) -> None:
    out = tmp_path / "gate.json"
    rc = main(
        [
            "--estimate-file",
            str(tmp_path / "missing.json"),
            "--out",
            str(out),
            "--allow-large",
            "false",
        ]
    )
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["estimator_failed"] is True
    assert json.loads(out.read_text())["estimator_failed"] is True


def test_cli_unwritable_out_still_prints_and_exits_zero(tmp_path, capsys) -> None:
    est = tmp_path / "estimate.json"
    est.write_text(json.dumps(BIG))
    blocker = tmp_path / "blocker"
    blocker.write_text("")
    rc = main(
        [
            "--estimate-file",
            str(est),
            "--out",
            str(blocker / "gate.json"),
            "--allow-large",
            "false",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert json.loads(captured.out.splitlines()[-1])["gated"] is True
    assert "could not write" in captured.err


def test_cli_out_written_sorted_descending(tmp_path, capsys) -> None:
    printed, written = _run(tmp_path, capsys, BIG, "--allow-large", "false")
    assert printed == written
    assert [t["estimated_loc"] for t in written["tasks"]] == [300, 40]
    assert (tmp_path / "sub").is_dir()


@pytest.mark.parametrize(
    "estimate",
    [
        "not json",
        [],
        {"estimated_loc_total": 1},
        {
            "estimated_loc_total": True,
            "tasks": [{"task": "t", "estimated_loc": True, "files": []}],
        },
        {
            "estimated_loc_total": 1,
            "tasks": [{"task": "t", "estimated_loc": 1, "files": "a.py"}],
        },
        {
            "estimated_loc_total": 1,
            "tasks": [
                {"task": "a", "estimated_loc": 5, "files": []},
                {"task": "b", "estimated_loc": -4, "files": []},
            ],
        },
    ],
)
def test_cli_invalid_shapes_fail_open(tmp_path, capsys, estimate) -> None:
    printed, _ = _run(tmp_path, capsys, estimate, "--allow-large", "false")
    assert printed["estimator_failed"] is True


def test_cli_accepts_fenced_estimate(tmp_path, capsys) -> None:
    fenced = f"```json\n{json.dumps(BIG)}\n```\n"
    printed, _ = _run(tmp_path, capsys, fenced, "--allow-large", "false")
    assert printed["estimator_failed"] is False
    assert printed["gated"] is True


def test_cli_accepts_fenced_estimate_with_surrounding_prose(tmp_path, capsys) -> None:
    text = f"Estimate:\n```json\n{json.dumps(BIG)}\n```\n\nThe 300 LOC task dominates."
    printed, _ = _run(tmp_path, capsys, text, "--allow-large", "false")
    assert printed["estimator_failed"] is False
    assert printed["gated"] is True


def test_cli_prose_without_json_fails_open(tmp_path, capsys) -> None:
    text = "No estimate.\n```\nnot json\n```\n"
    printed, _ = _run(tmp_path, capsys, text, "--allow-large", "false")
    assert printed["estimator_failed"] is True


def test_cli_sum_mismatch_reports_reason(tmp_path, capsys) -> None:
    est = tmp_path / "estimate.json"
    est.write_text(json.dumps({**BIG, "estimated_loc_total": 999}))
    argv = ["--estimate-file", str(est), "--out", str(tmp_path / "g.json")]
    main([*argv, "--allow-large", "false"])
    err = capsys.readouterr().err
    assert "999" in err and "340" in err
