"""Content guard for the blocked-reviewer coverage gate (issue #241).

A primary reviewer (generalist/security) that returns malformed output must be
repair-retried once before blocking, and if it still cannot produce conforming
output the run must report `incomplete` (not a clean pass) and surface the lost
dimension in the headline. These checks pin the wiring across the controller,
the failure-modes reference, the iteration policy, the schema, and the
run-metrics outcome whitelist so a later edit cannot silently re-open the bug.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTROLLER = (
    REPO_ROOT / "adversarial-review" / "skills" / "review-loop-controller" / "SKILL.md"
)
FM = REPO_ROOT / "adversarial-review" / "references" / "failure-modes.md"
POLICY = REPO_ROOT / "adversarial-review" / "references" / "iteration-policy.md"
SCHEMA = REPO_ROOT / "adversarial-review" / "references" / "output-schema.md"
AR_METRICS = REPO_ROOT / "adversarial-review" / "scripts" / "run_metrics.py"
APR_METRICS = REPO_ROOT / "adversarial-plan-review" / "scripts" / "run_metrics.py"


def _read(p: Path) -> str:
    assert p.is_file(), f"expected file missing: {p}"
    return p.read_text(encoding="utf-8")


def _terminal_summary_section(text: str) -> str:
    """Return the controller text from the Terminal-summary header onward.

    Position guards must be anchored to this section: the words `incomplete`,
    `Coverage loss:`, and `converged-clean` also appear earlier in the file
    (Reviewer Dispatch, Emit-run-metrics), so a whole-file `find()` would test
    the wrong occurrence.
    """
    idx = text.find("## Terminal summary")
    assert idx != -1, "controller SKILL.md must have a '## Terminal summary' section"
    return text[idx:]


# --- Repair / retry before blocking (change 1) ---------------------------


def test_fm6_documents_repair_retry():
    text = _read(FM).lower()
    assert "repair retry" in text
    # one retry, not infinite
    assert "single time" in text or "once" in text


def test_fm6_has_repair_turn_prompt_template():
    # A bare keyword is not enough — the verbatim repair-turn prompt must exist
    # so two implementers produce the same prompt.
    text = _read(FM)
    assert "REPAIR TURN" in text


def test_fm6_repair_turn_has_injection_controls():
    # The prior raw output is attacker-influenced (it came from the PR diff), so
    # the repair turn must wrap it in a data-envelope, truncate it, and instruct
    # the reviewer to treat it as inert data — mirroring the pr_context controls.
    text = _read(FM)
    assert "untrusted_prior_output" in text, (
        "repair-turn must wrap prior output in an untrusted_prior_output envelope"
    )
    assert "4000" in text or "4,000" in text, (
        "repair-turn must cap the embedded prior output length"
    )


def test_controller_repair_turn_references_injection_controls():
    # The controller dispatch instruction must point at the same injection
    # controls so the implementation does not embed prior output unguarded.
    text = _read(CONTROLLER)
    assert "untrusted_prior_output" in text


def test_controller_dispatch_documents_repair_retry():
    text = _read(CONTROLLER).lower()
    assert "repair retry" in text


def test_controller_repair_is_foreground():
    # The repair retry must block before the reviewer is marked blocked,
    # otherwise the result can arrive after the block decision (re-opens #241).
    text = _read(CONTROLLER)
    idx = text.lower().find("repair retry")
    assert idx != -1
    window = text[idx : idx + 1500].lower()
    assert "foreground" in window


def test_controller_repair_increments_agent_dispatches():
    # The retry is a real Agent dispatch and must be counted.
    text = _read(CONTROLLER)
    idx = text.lower().find("repair retry")
    assert idx != -1
    window = text[idx : idx + 1500]
    assert "agent_dispatches" in window


# --- Primary reviewer concept + incomplete outcome (change 2) ------------


def test_policy_defines_primary_reviewers():
    text = _read(POLICY).lower()
    assert "primary reviewer" in text
    # both primaries named together
    assert "generalist" in text and "security" in text


def test_policy_run_outcomes_lists_incomplete():
    text = _read(POLICY)
    assert "## Run Outcomes" in text
    idx = text.find("## Run Outcomes")
    assert "incomplete" in text[idx:]


def test_fm6_documents_blocked_primary_incomplete():
    text = _read(FM).lower()
    assert "incomplete" in text
    assert "primary" in text


def test_controller_outcome_table_has_incomplete():
    assert "incomplete" in _terminal_summary_section(_read(CONTROLLER))


def test_controller_incomplete_takes_precedence():
    # incomplete must be evaluated before the converged-* / cap-hit outcomes,
    # otherwise a clean-looking outcome can win first. Anchor to the Terminal
    # summary section so earlier prose mentions cannot satisfy the ordering.
    section = _terminal_summary_section(_read(CONTROLLER))
    i_incomplete = section.find("incomplete")
    i_clean = section.find("converged-clean")
    assert i_incomplete != -1 and i_clean != -1
    assert i_incomplete < i_clean, (
        "within the Terminal summary, incomplete must be listed before "
        "converged-clean in the ordered outcome evaluation"
    )


# --- Headline coverage-loss surfacing (change 3) -------------------------


def test_controller_headline_has_coverage_loss_line():
    assert "Coverage loss:" in _terminal_summary_section(_read(CONTROLLER))


def test_coverage_loss_is_outside_details_block():
    # The coverage-loss line must be in the headline, not buried in <details>.
    # Anchor to the Terminal summary so a <details> elsewhere can't fool it.
    section = _terminal_summary_section(_read(CONTROLLER))
    cov = section.find("Coverage loss:")
    details = section.find("<details>")
    assert cov != -1 and details != -1
    assert cov < details, (
        "Coverage loss must precede the first <details> block in the summary"
    )


# --- Schema + run-metrics whitelist (change 2 plumbing) ------------------


def test_schema_outcome_enum_includes_incomplete():
    text = _read(SCHEMA)
    assert "incomplete" in text


def test_run_metrics_whitelists_incomplete_both_copies():
    assert '"incomplete"' in _read(AR_METRICS)
    assert '"incomplete"' in _read(APR_METRICS)


def _load_module(path: Path, name: str):
    """Load a run_metrics copy directly from its file path.

    Avoids sys.path / sys.modules collisions between the two byte-identical
    copies (the scripts-tests conftest may already have imported one).
    """
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_run_metrics_accepts_incomplete_outcome():
    # validate_record must not raise for the new outcome — verify BOTH copies
    # so neither plugin's whitelist is left behind.
    for path, name in (
        (AR_METRICS, "_run_metrics_ar"),
        (APR_METRICS, "_run_metrics_apr"),
    ):
        mod = _load_module(path, name)
        rec = mod.build_record(
            run_id="20260101T000000",
            plugin="adversarial-review",
            mode="apply",
            outcome="incomplete",
            detail={},
        )
        mod.validate_record(rec)  # raises ValueError if outcome not whitelisted
