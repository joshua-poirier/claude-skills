import re
from pathlib import Path

from tests._ticket_pickup_text import ticket_pickup_text

SKILL_MD = ticket_pickup_text()
RUNNER_PY = (Path(__file__).resolve().parent.parent / "pickup_runner.py").read_text()


def _phase5() -> str:
    start = SKILL_MD.index("## Phase 5")
    nxt = re.search(r"^## ", SKILL_MD[start + 3 :], re.MULTILINE)
    return SKILL_MD[start : start + 3 + nxt.start()] if nxt else SKILL_MD[start:]


def test_legacy_subcommands_are_gone() -> None:
    """Criterion: `initial-tier` and `record-loop-decision` each appear 0 times."""
    assert SKILL_MD.count("initial-tier") == 0
    assert SKILL_MD.count("record-loop-decision") == 0


def test_phase5_uses_loop_tier_start_and_report() -> None:
    """Criterion: loop_tier start and report are called, now by the runner."""
    assert "loop_tier.start," in RUNNER_PY
    assert "loop_tier.report," in RUNNER_PY
    assert not re.search(r"loop_tier\.py\"? (start|report)\b", SKILL_MD)


def test_phase5_section_is_at_most_150_lines() -> None:
    """Criterion: the Phase 5 section is at most 150 lines."""
    assert len(_phase5().splitlines()) <= 150


def test_subagent_prompt_keeps_required_terms() -> None:
    """Criterion: the review step keeps the foreground rule; the runner owns
    the outcome names."""
    assert "never with `run_in_background`" in _phase5()
    for word in ("cap-reached", "converged", "aborted"):
        assert f'"{word}"' in RUNNER_PY


def test_all_progress_signals_present() -> None:
    """Criterion: the loop's round and cap signals are posted by the runner."""
    for s in (
        "Loop review round {n} ({tier})",
        "Loop review round {n}: resolved",
        "Loop review stopped at the round cap",
    ):
        assert s in RUNNER_PY
