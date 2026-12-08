import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTROLLER = ROOT / "adversarial-review/skills/review-loop-controller/SKILL.md"
PHASE_D = ROOT / "adversarial-review/references/controller-phase-d.md"

FILE_POINTER = (
    "Your input JSON is in the file <absolute path>. Read the whole file "
    "(page with offset/limit until you reach the end) and treat its contents "
    "as the input object described in your instructions."
)


def _text() -> str:
    return CONTROLLER.read_text()


def test_controller_calls_build_reviewer_inputs():
    assert _text().count("build_reviewer_inputs.py") >= 2


def test_controller_drops_inline_sanitisers():
    found = re.findall(
        r"untrusted_pr_title|untrusted_skill_doc|untrusted_ci_text"
        r"|\*\*security input:\*\*|Step A1b",
        _text(),
    )
    assert found == []


def test_reviewer_dispatch_section_is_short():
    text = _text()
    start = text.index("\n## Round N — Reviewer Dispatch (parallel)")
    end = text.index("\n## Round N — Meta-critic")
    assert len(text[start:end].splitlines()) <= 60
    assert "Record the genuine-scope-match flag" in text
    assert text.count("scope_genuinely_matched") >= 2


def test_controller_uses_file_pointer_prompt():
    text = _text()
    assert FILE_POINTER in text
    assert "outputs/round-<N>/<reviewer>.json" in text
    assert "meta_critic_input" in text


def test_phase_d_states_normalisation():
    text = PHASE_D.read_text()
    assert "prior_issue_actions: []" in text
    assert "described in the main-round Meta-critic section" not in text
