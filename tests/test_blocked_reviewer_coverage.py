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
TERMINAL = REPO_ROOT / "adversarial-review" / "references" / "controller-terminal.md"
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
    assert idx != -1, "controller-terminal.md must have a '## Terminal summary' section"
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
    assert "incomplete" in _terminal_summary_section(_read(TERMINAL))


def test_controller_incomplete_takes_precedence():
    # incomplete must be evaluated before the converged-* / cap-hit outcomes,
    # otherwise a clean-looking outcome can win first. Anchor to the Terminal
    # summary section so earlier prose mentions cannot satisfy the ordering.
    section = _terminal_summary_section(_read(TERMINAL))
    i_incomplete = section.find("incomplete")
    i_clean = section.find("converged-clean")
    assert i_incomplete != -1 and i_clean != -1
    assert i_incomplete < i_clean, (
        "within the Terminal summary, incomplete must be listed before "
        "converged-clean in the ordered outcome evaluation"
    )


# --- Headline coverage-loss surfacing (change 3) -------------------------


def test_controller_headline_has_coverage_loss_line():
    assert "Coverage loss:" in _terminal_summary_section(_read(TERMINAL))


def test_coverage_loss_is_outside_details_block():
    # The coverage-loss line must be in the headline, not buried in <details>.
    # Anchor to the Terminal summary so a <details> elsewhere can't fool it.
    section = _terminal_summary_section(_read(TERMINAL))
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


# --- degraded outcome for scope-matched non-primary reviewers (issue #237) --
#
# A *non-primary* reviewer (architecture/iac/iac_ci) that was eligible this run
# and whose scope genuinely matched the diff, but ends `blocked`, must report the
# new `degraded` outcome instead of `converged-with-blocked-reviewers`. An
# architecture block that occurred only on the best-effort fallback path (scope
# did not actually match) still reports `converged-with-blocked-reviewers`. These
# guards pin that wiring across the controller, failure-modes, iteration-policy,
# schema, and both run-metrics whitelists.


def _ordered_eval_list(section: str) -> str:
    r"""Return ONLY the numbered ordered-evaluation list from the Terminal summary.

    Bounded between the first list item (`1. \`incomplete\``) and the
    authoritative-classification paragraph that follows the list. Position guards
    must use this slice, not the whole section: the words `cap-hit` and
    `converged-clean` also appear in the prose *after* the list (and `cap-hit`
    appears inside condition 1's text), so a section-wide find() would match the
    wrong occurrence (feasibility review feas-002).
    """
    start = section.find("1. `incomplete`")
    end = section.find("This ordered evaluation", start)
    assert start != -1, "ordered evaluation must start with '1. `incomplete`'"
    assert end != -1, (
        "ordered evaluation must be followed by the authoritative paragraph"
    )
    return section[start:end]


def test_policy_run_outcomes_lists_degraded():
    text = _read(POLICY)
    idx = text.find("## Run Outcomes")
    assert idx != -1
    assert "degraded" in text[idx:]


def test_controller_outcome_enum_has_degraded():
    section = _terminal_summary_section(_read(TERMINAL))
    # present in both the Outcome: enum line and the ordered evaluation
    assert "degraded" in section
    assert "degraded" in _ordered_eval_list(section)


def test_controller_degraded_ordering():
    # Anchored to the numbered condition markers, not bare find() (feas-002).
    lst = _ordered_eval_list(_terminal_summary_section(_read(TERMINAL)))
    i_incomplete = lst.find("1. `incomplete`")
    i_degraded = lst.find("2. `degraded`")
    i_caphit = lst.find("3. `cap-hit`")
    i_clean = lst.find("`converged-clean`")
    assert i_incomplete != -1 and i_degraded != -1 and i_caphit != -1 and i_clean != -1
    # incomplete < degraded < cap-hit, and degraded before converged-clean
    assert i_incomplete < i_degraded < i_caphit, (
        "ordered evaluation must be incomplete -> degraded -> cap-hit"
    )
    assert i_degraded < i_clean


def test_controller_incomplete_outranks_degraded():
    lst = _ordered_eval_list(_terminal_summary_section(_read(TERMINAL)))
    assert lst.find("1. `incomplete`") < lst.find("2. `degraded`")


def test_fm6_documents_degraded_nonprimary():
    text = _read(FM).lower()
    assert "degraded" in text
    assert "non-primary" in text or "supplementary" in text
    assert "scope" in text


def test_policy_degraded_requires_genuine_scope_match():
    # The degraded rule must exclude the architecture best-effort fallback path.
    # Pin that the fallback exclusion is documented next to `degraded`.
    lst_item = _ordered_eval_list(_terminal_summary_section(_read(TERMINAL)))
    # within the degraded condition (item 2 up to item 3) the fallback must be excluded
    i_deg = lst_item.find("2. `degraded`")
    i_cap = lst_item.find("3. `cap-hit`")
    degraded_item = lst_item[i_deg:i_cap]
    assert "fallback" in degraded_item, (
        "degraded condition must exclude the architecture fallback path"
    )
    # and the policy §Convergence must say the same
    policy = _read(POLICY)
    assert "scope_genuinely_matched" in policy
    assert "fallback" in policy


def test_converged_with_blocked_narrowed_to_nonmatch():
    # Independent pin (risk-004): the narrowing must be present in BOTH files,
    # anchored to the converged-with-blocked-reviewers definition itself.
    for label, text in (
        ("controller", _terminal_summary_section(_read(TERMINAL))),
        ("policy", _read(POLICY)),
    ):
        idx = text.find("converged-with-blocked-reviewers")
        # the definition that carries the narrowing is not the first prose mention;
        # scan every occurrence for one whose nearby text excludes genuine matches
        found = False
        start = 0
        while True:
            idx = text.find("converged-with-blocked-reviewers", start)
            if idx == -1:
                break
            window = text[idx : idx + 320].lower()
            if "fallback" in window or "did not" in window or "not genuinely" in window:
                found = True
                break
            start = idx + 1
        assert found, f"{label} must narrow converged-with-blocked-reviewers"


def test_fm7_nonprimary_flows_to_degraded():
    # Pin the FM-7 -> degraded path independently (risk-005).
    text = _read(FM)
    found = False
    start = 0
    while True:
        idx = text.find("missing-prior-issue-actions", start)
        if idx == -1:
            break
        window = text[max(0, idx - 80) : idx + 240]
        if "degraded" in window:
            found = True
            break
        start = idx + 1
    assert found, "failure-modes.md must tie an FM-7 non-primary block to degraded"


def test_schema_outcome_enum_includes_degraded():
    assert "degraded" in _read(SCHEMA)


def test_run_metrics_whitelists_degraded_both_copies():
    assert '"degraded"' in _read(AR_METRICS)
    assert '"degraded"' in _read(APR_METRICS)


def test_run_metrics_accepts_degraded_outcome():
    # `degraded` belongs to the adversarial-review outcome vocabulary, so both
    # copies are exercised with plugin="adversarial-review" (mirroring the
    # incomplete test). The apr copy's own vocabulary is unchanged; its receipt
    # of the edit is guarded by test_run_metrics_copies_identical (risk-003).
    for path, name in (
        (AR_METRICS, "_run_metrics_ar_deg"),
        (APR_METRICS, "_run_metrics_apr_deg"),
    ):
        mod = _load_module(path, name)
        rec = mod.build_record(
            run_id="20260101T000000",
            plugin="adversarial-review",
            mode="apply",
            outcome="degraded",
            detail={},
        )
        mod.validate_record(rec)  # raises ValueError if outcome not whitelisted


def test_run_metrics_copies_identical():
    # The degraded edit touched both copies; they must stay byte-identical.
    assert AR_METRICS.read_bytes() == APR_METRICS.read_bytes()


def test_controller_records_architecture_scope_match_flag():
    text = _read(CONTROLLER)
    # the flag must appear in the reviewer-state init AND the architecture dispatch
    assert text.count("scope_genuinely_matched") >= 2
    assert "Record the genuine-scope-match flag" in text
