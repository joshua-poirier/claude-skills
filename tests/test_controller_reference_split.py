from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "adversarial-review/skills/review-loop-controller/SKILL.md"
REFS = ROOT / "adversarial-review/references"
FILES = {
    "controller-phase-c4.md": ["seen_canonical_keys"],
    "controller-phase-d.md": ["**D3:", "**Model selection for Phase D:**"],
    "controller-verification-gate.md": ["build_verification_finding"],
    "controller-terminal.md": [
        "## Terminal summary",
        "1. `incomplete`",
        "Coverage loss:",
        "write_record(rec",
    ],
}

TEXT = SKILL.read_text()
READ = (
    "in full now and follow it. "
    "Re-Read it if the conversation was compacted since you last read it."
)


def test_reference_files_exist_and_are_named_in_skill():
    for name in FILES:
        assert (REFS / name).is_file()
        assert f"references/{name}" in TEXT


def test_stubs_carry_read_wording():
    # C4, Dry-run exit, Phase D, Terminal summary, GitHub publishing, Emit run metrics
    assert TEXT.count(READ) >= 6


def test_skill_line_count_at_most_780():
    assert len(TEXT.splitlines()) <= 780


def test_reference_files_carry_moved_anchors():
    for name, anchors in FILES.items():
        body = (REFS / name).read_text()
        assert all(a in body for a in anchors)


def test_skill_no_longer_carries_moved_text():
    for s in ("Coverage loss:", "seen_canonical_keys", "build_verification_finding"):
        assert s not in TEXT
    assert "**Gate semantics and guarantees:**" in TEXT


def test_skill_keeps_headings_and_c4_label():
    for s in (
        "## Dry-run exit",
        "## Round N — Phase D: Post-implementer diff review (apply mode only)",
        "## Terminal summary",
        "## GitHub publishing",
        "## Emit run metrics (durable log)",
        "**C4:**",
    ):
        assert s in TEXT


def test_phase_map_after_overview_names_files():
    assert TEXT.index("## Overview") < TEXT.index("## Phase map")
    section = TEXT.split("## Phase map", 1)[1].split("\n## ", 1)[0]
    assert len(section.strip().splitlines()) <= 15
    assert all(name in section for name in FILES)
    assert "If this skill text ends before `## Emit run metrics`" in section
