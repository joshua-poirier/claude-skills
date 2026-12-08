from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "adversarial-review/skills/context-builder/SKILL.md"
LIMITS = ROOT / "adversarial-review/references/context-builder-limitations.md"
CONTROLLER = ROOT / "adversarial-review/skills/review-loop-controller/SKILL.md"

FIELDS = [
    "diff_payload",
    "acceptance_criteria",
    "shared_symbols",
    "dependency_gaps",
    "lifecycle_protection_removals",
    "ruff_format_failures",
    "stale_base_overlaps",
    "target_conflicts",
    "reference_files",
    "removed_symbol_callers",
    "security_path_globs",
    "iac_detected",
    "iac_prompt_modified",
    "iac_ci_detected",
    "prompt_modified_reviewers",
    "prompt_defense_missing",
    "architecture_docs",
    "architecture_scope_map",
    "changelog_inconsistencies",
    "referenced_skill_docs",
    "pr_context",
    "ci_status",
    "repo_conventions",
]


def test_skill_is_thin_wrapper():
    text = SKILL.read_text()
    assert len(text.splitlines()) <= 90
    assert "build_context.py" in text
    assert "Use the Read tool to confirm" not in text
    assert "python3 -c" not in text
    assert "Do not Read `context-round-<N>.json` into the main thread." in text


def test_skill_pins_and_contract():
    text = SKILL.read_text()
    for s in (
        "do not read or interpret `.adversarial-review.yaml` directly",
        "Do not print `config_warnings` here.",
        "Error: build_context failed:",
        "## Important constraints",
        "references/context-builder-limitations.md",
        "references/contracts.md",
        '"empty"',
        '"abort"',
        '"ok"',
    ):
        assert s in text, s
    assert text.count("before dispatching any reviewer") >= 2
    script = (ROOT / "adversarial-review/scripts/build_context.py").read_text()
    for f in FIELDS:
        assert f in text, f
        assert f in script, f


def test_limitations_moved():
    text = LIMITS.read_text()
    assert "Requires git >= 2.38" in text
    assert "Autofix does not commit" in text
    paras = [
        line
        for line in text.splitlines()
        if "Known limitation" in line or "**Limitations:**" in line
    ]
    assert len(paras) == 10
    assert sum(line.startswith("## ") for line in text.splitlines()) >= 1


def test_controller_and_docs_wiring():
    ctrl = CONTROLLER.read_text()
    assert "payload is at `context_path`" in ctrl
    assert "Read individual fields from `context_path`" in ctrl
    assert 'status == "empty"' in ctrl
    assert "Nothing to review" in ctrl
    assert "`files == 0`" in ctrl
    contracts = (ROOT / "adversarial-review/references/contracts.md").read_text()
    assert "context_path" in contracts and "status" in contracts
    readme = (ROOT / "adversarial-review/scripts/README.md").read_text()
    assert "build_context.py" in readme and "context-builder" in readme
