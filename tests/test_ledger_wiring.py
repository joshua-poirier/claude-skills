import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AR = ROOT / "adversarial-review"
SKILL = AR / "skills/review-loop-controller/SKILL.md"
REFS = AR / "references"
RECONCILE = 'ledger.py" reconcile'


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _reconcile_block(text: str) -> str:
    start = text.index(RECONCILE)
    end = text.index("```", start)
    return text[start:end]


def test_controller_calls_ledger_reconcile():
    for p in (
        SKILL,
        REFS / "controller-phase-d.md",
        REFS / "controller-verification-gate.md",
    ):
        assert _read(p).count(RECONCILE) >= 1, p
    for name in ("controller-phase-d.md", "controller-verification-gate.md"):
        assert "--add-only" in _reconcile_block(_read(REFS / name)), name


def test_controller_drops_manual_keying():
    pattern = (
        r"B1: Compute snippet fingerprints|B2: Compute canonical keys"
        r"|from normalize_diff import canonical_key"
    )
    assert re.findall(pattern, _read(SKILL)) == []


def test_c4_keeps_canonical_key_snippet():
    assert (
        _read(REFS / "controller-phase-c4.md").count(
            "from normalize_diff import canonical_key"
        )
        == 1
    )


def test_phase_b_section_is_short():
    text = _read(SKILL)
    start = text.index("## Round N — Phase B: Ledger update")
    end = text.index("\n## ", start + 1)
    assert len(text[start:end].splitlines()) <= 20


def test_no_dangling_phase_b_step_refs():
    pattern = re.compile(r"Phase B[1-5]|B1/B2|B5 formula")
    hits = [str(p) for p in AR.rglob("*.md") if pattern.search(_read(p))]
    assert hits == []


def test_add_only_sites_and_outputs():
    phase_d = _read(REFS / "controller-phase-d.md")
    gate = _read(REFS / "controller-verification-gate.md")
    assert "--reviewer-outputs" not in _reconcile_block(phase_d)
    assert "--reviewer-outputs" not in _reconcile_block(gate)
    assert "phase-d-meta-critic.json" in _reconcile_block(phase_d)
    assert "verification-meta-critic.json" in _reconcile_block(gate)
    assert "outputs/round-<N>/meta-critic.json" in _read(SKILL)
    terminal = _read(REFS / "controller-terminal.md")
    dry = terminal[terminal.index("## Dry-run exit") :].split("\n## ", 2)[0]
    assert "ledger.json" in dry
    assert "skip the gate's ledger integration" in gate
    for text in (_read(SKILL), phase_d, gate):
        after = text[text.index(RECONCILE) :]
        assert "load `.adversarial-review/ledger.json` as `ledger`" in after or (
            "load .adversarial-review/ledger.json as `ledger`" in after
        )
