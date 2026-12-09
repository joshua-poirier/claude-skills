import pathlib
import re

ROOT = pathlib.Path(__file__).parent.parent.parent
SKILL_DIR = ROOT / "skills" / "adversarial-plan-review"
SKILL = (SKILL_DIR / "SKILL.md").read_text()
META_CRITIC = (ROOT / "agents" / "meta-critic.md").read_text()
VOCAB = "<skill_base_dir>/../../references/reviewer-domains.md"


def _phase3() -> str:
    start = SKILL.index("## Phase 3")
    return SKILL[start : SKILL.index("### Empty findings guard", start)]


def test_dispatch_sends_absolute_vocabulary_path() -> None:
    assert f'"vocabulary_path": "{VOCAB}"' in _phase3()


def test_build_ledger_receives_vocabulary() -> None:
    cmd = re.search(r"python3 .*build_ledger\.py.*", SKILL)
    assert cmd and f'--vocabulary "{VOCAB}"' in cmd.group(0)


def test_controller_handles_vocabulary_failure_and_warns() -> None:
    phase3 = _phase3()
    assert "rerun once without `--vocabulary`" in phase3
    assert "unknown_slugs" in phase3


def test_meta_critic_reads_vocabulary_path_only() -> None:
    assert "vocabulary_path" in META_CRITIC
    assert "adversarial-plan-review/references/reviewer-domains.md" not in META_CRITIC
    assert '{"error":' in META_CRITIC


def test_vocabulary_path_resolves_from_skill_dir() -> None:
    resolved = SKILL_DIR / VOCAB.removeprefix("<skill_base_dir>/")
    assert resolved.resolve().is_file()
