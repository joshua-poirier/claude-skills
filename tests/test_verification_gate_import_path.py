import re
from pathlib import Path

GATE = (
    Path(__file__).resolve().parent.parent
    / "adversarial-review/references/controller-verification-gate.md"
)


def _step_2_bash_block() -> str:
    text = GATE.read_text(encoding="utf-8")
    after = text[text.index("**Step 2-bash") :]
    return re.search(r"```bash\n(.*?)```", after, re.S).group(1)


def test_gate_imports_run_verification_from_the_installed_plugin():
    block = _step_2_bash_block()
    assert "sys.path.insert(0, '<skill_base_dir>/../../scripts')" in block


def test_gate_never_imports_from_the_reviewed_repository():
    assert "'adversarial-review' / 'scripts'" not in _step_2_bash_block()


def test_gate_reads_base_ref_in_python_without_shell_interpolation():
    block = _step_2_bash_block()
    assert "base_ref" in block
    assert "BASE_REF=" not in block
    assert "base=base" in block


def test_gate_runs_in_background_with_room_for_the_targeted_fallback():
    text = GATE.read_text(encoding="utf-8")
    before = text[text.index("**Step 2-bash") : text.index("```bash")]
    assert "run_in_background: true" in before
    assert "timeout: 3600000" in before
