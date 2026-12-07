from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = REPO_ROOT / "ticket-pickup" / "skills" / "ticket-pickup"


def test_skill_md_within_byte_and_line_budget():
    data = (SKILL_DIR / "SKILL.md").read_bytes()
    assert len(data) <= 16_000
    assert len(data.decode("utf-8").splitlines()) <= 200


def test_skill_md_has_no_phase_or_summary_sections():
    lines = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8").splitlines()
    assert not [ln for ln in lines if ln.startswith("## Phase ")]
    assert not [ln for ln in lines if ln.startswith("## Terminal summary")]


def test_every_phase_file_within_300_lines():
    files = list((SKILL_DIR / "phases").glob("*.md"))
    assert files
    for p in files:
        assert len(p.read_text(encoding="utf-8").splitlines()) <= 300, p.name


def test_phase_loop_covers_variables_and_phase_6b():
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    loop = " ".join(skill.split("## Phase-file loop")[1].split())
    assert "`{CLAUDE_PLUGIN_ROOT}` placeholder" in loop
    assert "`{CLAUDE_SKILL_DIR}` placeholder" in loop
    assert "phase-6b.md" in loop
    phase_6 = (SKILL_DIR / "phases" / "phase-6.md").read_text(encoding="utf-8")
    last = phase_6.splitlines()[-1]
    assert last == "Next, Read `phase-6b.md` in this same directory and follow it."


def test_every_phase_file_is_referenced():
    files = sorted((SKILL_DIR / "phases").glob("*.md"))
    assert files
    texts = {p.name: p.read_text(encoding="utf-8") for p in files}
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    for p in files:
        others = [t for n, t in texts.items() if n != p.name]
        assert p.name in skill or any(p.name in t for t in others), p.name
