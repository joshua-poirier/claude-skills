import pathlib
import re

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent
    / "skills"
    / "ticket-pickup"
    / "SKILL.md"
).read_text()


def _phase5() -> str:
    start = SKILL_MD.index("## Phase 5")
    nxt = re.search(r"^## ", SKILL_MD[start + 3 :], re.MULTILINE)
    return SKILL_MD[start : start + 3 + nxt.start()] if nxt else SKILL_MD[start:]


def test_legacy_subcommands_are_gone() -> None:
    """Criterion: `initial-tier` and `record-loop-decision` each appear 0 times."""
    assert SKILL_MD.count("initial-tier") == 0
    assert SKILL_MD.count("record-loop-decision") == 0


def test_phase5_uses_loop_tier_start_and_report() -> None:
    """Criterion: `loop_tier.py start` and `loop_tier.py report` each appear."""
    assert re.search(r"loop_tier\.py\"? start\b", SKILL_MD)
    assert re.search(r"loop_tier\.py\"? report\b", SKILL_MD)


def test_phase5_section_is_at_most_150_lines() -> None:
    """Criterion: the Phase 5 section is at most 150 lines."""
    assert len(_phase5().splitlines()) <= 150


def test_subagent_prompt_keeps_required_terms() -> None:
    """Criterion: sub-agent prompt keeps foreground rule and outcome names."""
    start = SKILL_MD.index("Run the following loop until an exit condition is met.")
    end = SKILL_MD.index("Report exactly one of:", start)
    prompt = SKILL_MD[start:end]
    assert "never with `run_in_background`" in prompt
    tail = SKILL_MD[end : end + 2000]
    for word in ("cap-reached", "converged", "aborted"):
        assert word in prompt + tail


def test_all_progress_signals_present() -> None:
    """Criterion: all four progress-signal strings are present."""
    for s in (
        "Loop review complete.",
        "Loop review aborted — auto_commit.py",
        "did not return a usable report",
        "Loop review stopped — round cap reached",
    ):
        assert s in SKILL_MD
