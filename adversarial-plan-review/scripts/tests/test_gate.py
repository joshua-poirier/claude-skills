import pytest
from gate import evaluate_gate, evaluate_skip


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
