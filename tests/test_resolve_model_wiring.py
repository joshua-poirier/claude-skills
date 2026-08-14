"""Content guard for the resolve_model.py wiring (issue #389)."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_MD = (
    REPO_ROOT
    / "adversarial-plan-review"
    / "skills"
    / "adversarial-plan-review"
    / "SKILL.md"
)
RESOLVE_MODEL = REPO_ROOT / "adversarial-plan-review" / "scripts" / "resolve_model.py"
# estimator, triage, meta_critic and plan_reviser are each dispatched from a
# single named step in SKILL.md, so each gets its own literal
# `models_resolved.<key>` reference. The five specialist reviewers
# (completeness, feasibility, alternatives, scope, risk) are dispatched from
# one parameterised Phase 2 block ("model=models_resolved.<reviewer>"), not
# five separate literal references — checked separately below.
SINGLETON_AGENT_KEYS = ("estimator", "triage", "meta_critic", "plan_reviser")


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def test_skill_invokes_resolve_model_as_runnable_command() -> None:
    text = _read(SKILL_MD)
    assert re.search(r"python3 .*resolve_model\.py", text), (
        "SKILL.md must give a runnable resolve_model.py invocation, not an "
        "inline `python3 -c` heredoc (issue #389)"
    )


def test_resolve_model_is_runnable_as_a_script() -> None:
    text = _read(RESOLVE_MODEL)
    assert '__name__ == "__main__"' in text, (
        "resolve_model.py must be runnable as a script — SKILL.md invokes it "
        "via `python3 resolve_model.py <repo_root>` (issue #389)"
    )


def test_no_dispatch_site_still_cites_frontmatter_for_a_model() -> None:
    text = _read(SKILL_MD)
    assert "declared in the agent's frontmatter" not in text, (
        "a dispatch site still claims a model is declared in frontmatter — "
        "Task 3 removes those pins, so every dispatch must resolve its model "
        "from models_resolved instead (issue #389)"
    )


def test_every_singleton_agent_key_has_an_explicit_models_resolved_dispatch() -> None:
    """Root-cause guard: once the frontmatter `model:` pin is gone (Task 3),
    a dispatch site that forgets to pass a model falls back to silently
    inheriting the parent's model instead of erroring. Pin that each
    individually-dispatched agent is still wired to models_resolved."""
    text = _read(SKILL_MD)
    for key in SINGLETON_AGENT_KEYS:
        assert re.search(rf"models_resolved\.{re.escape(key)}\b", text), (
            f"no dispatch site references models_resolved.{key} — the "
            "controller must pass model= explicitly for every agent "
            "(issue #389)"
        )


def test_specialist_reviewers_pass_model_explicitly() -> None:
    """The five Phase 2 reviewers are dispatched from one parameterised
    block, not five separate named steps — pin the parameterised pass-through
    instead of a literal key per reviewer."""
    text = _read(SKILL_MD)
    assert re.search(r"model=models_resolved\.<reviewer>", text), (
        "Phase 2 must pass model=models_resolved.<reviewer> explicitly for "
        "each specialist reviewer dispatch (issue #389)"
    )


def test_skill_surfaces_config_warnings() -> None:
    """A silently-defaulted `models.*` key the operator did set is the
    failure this wiring exists to surface; the warnings only help if the
    skill is told to PRINT them — merely naming the field would satisfy a
    bare substring check. Mirrors
    test_config_parser_wiring.test_controller_surfaces_config_warnings."""
    text = _read(SKILL_MD)
    assert re.search(r"(?i)`?config_warnings`?[^.]*\bprint\b", text), (
        "SKILL.md must instruct printing resolve_model's config_warnings to "
        "the operator, not just mention the field (issue #389)"
    )


def test_skill_resolves_repo_root_before_calling_resolve_model() -> None:
    """resolve_model.py never raises on a bad path — an unresolved repo_root
    would silently discard the operator's `models.*` config. The binding
    must also come before the invocation it feeds, and must abort rather
    than pass an empty string through. Mirrors
    test_config_parser_wiring.test_consumers_resolve_repo_root_before_calling_the_parser."""
    text = _read(SKILL_MD)
    binding = re.search(
        r"repo_root=\$\(git rev-parse --show-toplevel\)\s*\|\|\s*exit 1", text
    )
    assert binding, (
        "SKILL.md must resolve repo_root via `git rev-parse "
        "--show-toplevel || exit 1` — an empty repo_root makes "
        "resolve_model.py silently resolve against cwd instead of the repo "
        "root (issue #389)"
    )
    invocation = re.search(r"python3 .*resolve_model\.py", text)
    assert invocation and binding.start() < invocation.start(), (
        "SKILL.md must bind repo_root BEFORE the resolve_model.py "
        "invocation that consumes it (issue #389)"
    )
