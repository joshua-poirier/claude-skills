"""Content guard for the deterministic config parser wiring (issue #388).

`.adversarial-review.yaml` used to be read by instructing the model to open and
interpret the YAML itself, so round 1 and round 5 of the same run could resolve
`max_rounds` or `models.generalist.default` differently with no error — just
silent behavioural drift. #388 replaced that with `scripts/parse_config.py`.

Prose is the easiest thing in this repo to regress: a later edit can quietly
reintroduce "read `.adversarial-review.yaml` and use these defaults" without
touching a line of Python. These tests pin the wiring so that regression fails
in CI instead of silently degrading every run.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS = REPO_ROOT / "adversarial-review" / "skills"
CONSUMERS = (
    SKILLS / "context-builder" / "SKILL.md",
    SKILLS / "review-loop-controller" / "SKILL.md",
)
PARSE_CONFIG = REPO_ROOT / "adversarial-review" / "scripts" / "parse_config.py"


def _invocation(path: Path) -> str:
    script = (
        "build_context" if path.parent.name == "context-builder" else "parse_config"
    )
    return rf"python3 .*{script}\.py"


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def test_consumers_invoke_the_parser_as_a_runnable_command() -> None:
    """A named function alone is not actionable — the skill needs a command."""
    for path in CONSUMERS:
        text = _read(path)
        assert re.search(_invocation(path), text), (
            f"{path.name} must give a runnable config-script invocation, not "
            "just name the function (issue #388)"
        )


def test_parser_is_runnable_as_a_script() -> None:
    """The invocation above only works if the script has a __main__ block."""
    text = _read(PARSE_CONFIG)
    assert '__name__ == "__main__"' in text, (
        "parse_config.py must be runnable as a script — both SKILL.md consumers "
        "invoke it via `python3 parse_config.py <repo_root>` (issue #388)"
    )


def test_consumers_do_not_reintroduce_prose_yaml_reading() -> None:
    """The exact anti-pattern #388 removed: the skill opening the YAML itself
    and being handed a defaults table to apply by reasoning."""
    for path in CONSUMERS:
        text = _read(path)
        assert not re.search(
            r"(?i)(read|load)\s+`?\.adversarial-review\.yaml`?\s+"
            r"(config\s+)?(if it exists|\(or defaults\)|and)",
            text,
        ), (
            f"{path.name} must not instruct reading .adversarial-review.yaml "
            "directly — that is the LLM-prose config drift #388 removed"
        )


def test_context_builder_forbids_direct_yaml_interpretation() -> None:
    text = _read(SKILLS / "context-builder" / "SKILL.md")
    assert re.search(
        r"(?i)do not read or interpret\s+`\.adversarial-review\.yaml`\s+directly", text
    ), (
        "context-builder must keep the explicit prohibition on interpreting the "
        "config file itself (issue #388)"
    )


def test_controller_surfaces_config_warnings() -> None:
    """A silently-defaulted key the operator did set is the failure #388 exists
    to remove; the warnings only help if the skill is told to PRINT them —
    merely naming the field would satisfy a bare substring check.

    Only the controller prints them. context-builder runs once per round and
    deliberately does not (see the companion test), so requiring it of every
    consumer would pin noise instead of coverage."""
    text = _read(SKILLS / "review-loop-controller" / "SKILL.md")
    assert re.search(r"(?i)`?config_warnings`?[^.]*\bprint\b", text), (
        "review-loop-controller/SKILL.md must instruct printing parse_config's "
        "config_warnings to the operator, not just mention the field (#388)"
    )


def test_context_builder_does_not_reprint_config_warnings_each_round() -> None:
    """It runs once per round, and the config cannot change mid-run."""
    text = _read(SKILLS / "context-builder" / "SKILL.md")
    assert re.search(r"(?i)do not print\s+`?config_warnings`?", text), (
        "context-builder/SKILL.md must keep the explicit instruction NOT to "
        "reprint config_warnings every round (issue #388)"
    )


def test_consumers_resolve_repo_root_before_calling_the_parser() -> None:
    """parse_config never raises on a bad path — it returns the full default
    surface with no warning — so an unresolved repo_root silently discards the
    operator's whole config. The binding must also come before the invocation
    it feeds, and must abort rather than pass an empty string through."""
    for path in CONSUMERS:
        text = _read(path)
        binding = re.search(
            r"repo_root=\$\(git rev-parse --show-toplevel\)\s*\|\|\s*exit 1", text
        )
        assert binding, (
            f"{path.name} must resolve repo_root via `git rev-parse "
            "--show-toplevel || exit 1` — an empty repo_root makes "
            "parse_config.py silently emit all-defaults and exit 0 (issue #388)"
        )
        invocation = re.search(_invocation(path), text)
        assert invocation and binding.start() < invocation.start(), (
            f"{path.name} must bind repo_root BEFORE the parse_config.py "
            "invocation that consumes it (issue #388)"
        )


def test_no_skill_calls_resolve_model_with_the_old_two_arg_signature() -> None:
    """Root-cause guard, not a per-file one: #388 changed `resolve_model` from
    `(reviewer, round)` to `(models, reviewer, round)`, and the first two review
    passes each missed a different file still on the old form. Check every
    SKILL.md in the plugin so the next signature change cannot drift again."""
    for path in sorted(SKILLS.glob("*/SKILL.md")):
        text = _read(path)
        for call in re.finditer(r"resolve_model\(([^,)]*)", text):
            first_arg = call.group(1).strip()
            assert first_arg == 'config["models"]', (
                f"{path.name} calls resolve_model with first argument "
                f"{first_arg!r}; it must be the resolved models dict, "
                'config["models"] (issue #388)'
            )
