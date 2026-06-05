"""Enforce that the two run_metrics.py copies stay byte-identical (SI-0).

If this test fails, copy the changed file to the other plugin and re-run.
"""

import pathlib

_ROOT = pathlib.Path(__file__).parent.parent
_AR = _ROOT / "adversarial-review/scripts/run_metrics.py"
_APR = _ROOT / "adversarial-plan-review/scripts/run_metrics.py"


def test_run_metrics_copies_are_byte_identical() -> None:
    assert _AR.exists(), f"Missing: {_AR}"
    assert _APR.exists(), f"Missing: {_APR}"
    assert _AR.read_bytes() == _APR.read_bytes(), (
        "adversarial-review/scripts/run_metrics.py and "
        "adversarial-plan-review/scripts/run_metrics.py have diverged. "
        "Copy the changed version to the other plugin and re-run."
    )
