"""A run stopping with the verification gate still failing is never clean (issue #682)."""

from __future__ import annotations

from pathlib import Path

REFS = Path(__file__).resolve().parent.parent / "adversarial-review" / "references"


def _read(name: str) -> str:
    return (REFS / name).read_text(encoding="utf-8")


def _cap_hit_condition() -> str:
    terminal = _read("controller-terminal.md")
    return terminal.split("3. `cap-hit`", 1)[1].split("\n4. ", 1)[0]


def test_cap_hit_condition_covers_unresolved_verification_failure() -> None:
    condition = _cap_hit_condition()
    assert "verification_runs" in condition
    assert "`failed`" in condition


def test_terminal_summary_names_failing_verification_command() -> None:
    terminal = _read("controller-terminal.md")
    line = next(
        ln
        for ln in terminal.splitlines()
        if ln.startswith("Unresolved verification failure:")
    )
    assert "cmd_signature" in line


def test_iteration_policy_cap_hit_row_covers_verification_failure() -> None:
    row = next(
        ln
        for ln in _read("iteration-policy.md").splitlines()
        if ln.startswith("| `cap-hit`")
    )
    assert "verification" in row


def test_early_stop_defers_to_terminal_classification() -> None:
    gate = _read("controller-verification-gate.md")
    assert (
        "controller-terminal.md"
        in gate.split("→ STOP (cap-hit", 1)[1].split("\n", 1)[0]
    )
