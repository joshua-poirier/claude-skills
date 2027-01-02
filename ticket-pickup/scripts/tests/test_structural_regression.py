"""Structural regression guards for epic #427 (T7, ticket #434): these fail
if the pre-epic behaviors the epic removed — an unconditional all-specialist
plan-review fan-out, or an unbounded self-improvement artifact — silently
reappear. Unlike test_classify_profile.py and
test_build_self_improvement.py (which test specific mechanisms in
isolation), these assert the *shape* of the default/committed behavior
directly, so a change to either mechanism that quietly restores the old
behavior trips a test even if the narrower unit tests still pass."""

import inspect
import pathlib
import re

import build_self_improvement as bsi
import pickup_runner
import recurrence
import redact_secrets
import run_state
from classify_profile import PROFILES

from tests._ticket_pickup_text import ticket_pickup_text

SKILL_MD = ticket_pickup_text()
AGENT_MD = (
    pathlib.Path(__file__).parent.parent.parent / "agents" / "review-improvement.md"
).read_text()
AGENT_2B_MD = (
    pathlib.Path(__file__).parent.parent.parent
    / "agents"
    / "plan-review-improvement.md"
).read_text()
SUMMARY_PY = (pathlib.Path(__file__).parent.parent / "summary.py").read_text()
RUNNER_PY = (pathlib.Path(__file__).parent.parent / "pickup_runner.py").read_text()


def test_default_profile_does_not_fan_out_to_all_reviewers() -> None:
    """The standard (no-signal) profile must stay a strict subset of the
    full five-reviewer set, and Phase 2 must pass the classifier's choice
    through rather than hardcoding a roster. If either fails,
    /ticket-pickup's Phase 2 has regressed to dispatching all five
    plan-review specialists on every routine ticket, defeating T3's entire
    purpose."""
    full_set = set(PROFILES["architecture"])
    assert full_set == {
        "completeness",
        "feasibility",
        "alternatives",
        "scope",
        "risk",
    }
    assert set(PROFILES["standard"]) < full_set
    assert "--reviewers <reviewers, comma-joined>" in SKILL_MD


def test_skill_md_still_bounds_self_improvement_artifact_by_count() -> None:
    assert bsi.COUNT_CAP == 40
    capped = bsi.cap([{"createdAt": f"2026-01-01T00:00:{i:02d}Z"} for i in range(45)])
    assert (len(capped["kept"]), capped["total"], capped["omitted"]) == (40, 45, 5)


def test_skill_md_still_redacts_untrusted_text_via_extracted_script() -> None:
    assert bsi.redact is redact_secrets.redact
    assert "Write the following to /tmp/redact-secrets.py" not in SKILL_MD


def test_context_builder_is_a_foreground_script_step() -> None:
    source = inspect.getsource(pickup_runner._context_builder)
    assert len(source.splitlines()) <= 40
    assert '"build_self_improvement.py"' in source
    assert '"--out", ".context/self-improvement.md", "--base", base]' in source
    assert "improve-review skipped — context build {status}" in source
    assert 'if status not in ("written", "skipped", "failed"):' in source
    assert 'f"Redaction failed: {why}"' in source
    assert '"PR Record and Copilot Record omitted."' in source
    assert "/tmp/si-" not in SKILL_MD
    assert "--purpose context-builder" not in SKILL_MD


def test_phase5_prompt_requires_foreground_review() -> None:
    """Ticket #489: the Phase 5 loop sub-agent backgrounded its reviewer and
    ended its turn with an interim "still running" reply, which Phase 5
    records as a false `aborted`. phase-5.md must keep demanding foreground
    dispatch, and the runner's review prompt repeats it."""
    section = _section(SKILL_MD, "## Phase 5")
    assert "FOREGROUND" in section
    assert "never with `run_in_background`" in section
    assert "with every reviewer in the foreground" in RUNNER_PY


def test_improve_review_siblings_search_backlog_before_filing() -> None:
    """Ticket #474: siblings 2a/2b must search the backlog (--state all)
    before filing, and their filing commands must carry priority: medium —
    otherwise every coverage gap gets refiled as a fresh duplicate on every
    --improve-review run (the exact regrowth the 2026-09-20 170-issue triage
    was meant to stop)."""
    for doc in (AGENT_MD, AGENT_2B_MD):
        assert (
            doc.count("gh issue list --repo Lubricate-AI/claude-skills --state all")
            == 1
        )
        assert doc.count('--label "priority: medium"') == 1
        assert "recurrence.py" in doc
    assert (
        SKILL_MD.count("gh issue list --repo Lubricate-AI/claude-skills --state all")
        == 0
    )
    # `body` and `updatedAt` are load-bearing, not decoration: the judging
    # rules weight body-content overlap for closed hits and break
    # most-specific-match ties on last activity, and re-fetching them per hit
    # with `gh issue view` is outside the siblings' command carve-out.
    for doc in (AGENT_MD, AGENT_2B_MD):
        assert doc.count("--json number,title,state,labels,url,body,updatedAt") == 1
    # ...but 20 full bodies plus raw label objects is ~130KB against this repo,
    # which overflows the Bash tool's inline-output cap and returns a ~2KB
    # non-JSON preview. The siblings' own "output isn't valid JSON" rule then
    # aborts every gap — filing nothing and recording no recurrence. The `--jq`
    # projection (~23KB) is the only thing standing between the flow and that,
    # so `body` must never appear in the field list without it.
    for doc in (AGENT_MD, AGENT_2B_MD):
        assert (
            doc.count(
                "--jq '[.[] | {number,title,state,url,updatedAt,"
                "labels:[.labels[].name],body:.body[:800]}]'"
            )
            == 1
        )


def test_skill_md_recurrence_invocations_pass_every_required_cli_flag() -> None:
    """SKILL.md's prose is the only caller of recurrence.py, so a flag rename
    that updates build_parser() but not the prose breaks the live
    --improve-review flow with a fully green suite. Derive the expected flags
    from the parser itself rather than restating them, so the two cannot
    drift."""
    # `option_strings` filter assumes every required argument stays a flag; a
    # required *positional* would silently drop out of this set. recurrence.py
    # has none and has no reason to grow one, but that is the assumption.
    required = {
        action.option_strings[0]
        for action in recurrence.build_parser()._actions
        if action.required and action.option_strings
    }
    assert required
    blocks = [
        chunk.split("```")[0]
        for chunk in (
            AGENT_MD.split('python3 "<recurrence_py>"')[1:]
            + AGENT_2B_MD.split('python3 "<recurrence_py>"')[1:]
        )
    ]
    assert len(blocks) == 2, "expected one invocation block in each of siblings 2a/2b"
    for block in blocks:
        assert required <= set(block.split()), sorted(required - set(block.split()))


def test_reproducibility_bar_precedes_the_backlog_search_in_both_siblings() -> None:
    """The "clearly reproducible only" bar used to gate the single mutation
    these siblings could make (`gh issue create`). The backlog search added by
    #474 introduced an earlier one — an open match records a recurrence
    comment and, at two recurrences, promotes the issue's priority. If the bar
    drifts back below the search, a one-off style preference that happens to
    match a backlog anchor mutates a live issue with no automated undo."""
    # Split per sibling first. Comparing two flat document-order lists would
    # let a bar hoisted out of 2b and into 2a's section still satisfy the
    # pairwise comparison, which is the one drift that matters least but is
    # also the easiest to rule out.
    assert SKILL_MD.count("### Sibling 2b") == 1
    for section in (AGENT_MD, AGENT_2B_MD):
        bar = section.find("Only carry forward gaps that are clearly reproducible")
        search = section.find("Before filing anything, search the backlog")
        assert bar != -1 and search != -1
        assert bar < search


def test_improve_review_siblings_use_disjoint_recurrence_temp_files() -> None:
    """Siblings 2a and 2b run concurrently and both shell out to recurrence.py.
    Unindexed, un-namespaced temp filenames would let one sibling `cat` the
    other's --pr-url/--source-url value and post it against the wrong issue on
    a public tracker, with no automated undo."""
    for stem in ("recurrence-pr-url", "recurrence-source-url", "backlog-search"):
        assert AGENT_MD.count(f".context/{stem}-<n>.txt") == 2
        assert AGENT_2B_MD.count(f".context/{stem}-2b-<n>.txt") == 2
        assert f".context/{stem}.txt" not in AGENT_MD
        assert f".context/{stem}.txt" not in AGENT_2B_MD
    # recurrence.py names its own comment scratch file after the issue number
    # alone, so the two siblings must not share a --tmp-dir either.
    assert AGENT_MD.count("--tmp-dir .context\n") == 1
    assert AGENT_2B_MD.count("--tmp-dir .context\n") == 0
    assert AGENT_2B_MD.count("--tmp-dir .context/2b") == 2
    assert SKILL_MD.count("--tmp-dir .context/2b") == 0


def test_phase2_plan_lint_continues_past_ponytail_review() -> None:
    """ponytail-review ends its output with a terminal `net:` / `Lean already.
    Ship.` line and "stop"; the orchestrator took that as the end of its turn,
    so step 5b/5c, the `Plan lint:` line, and step 6 never ran (#496). This is
    a wording guard only: it fails if the continuation sentence or the
    mandatory `Plan lint:` line is dropped, but cannot prove the model keeps
    going."""
    start = SKILL_MD.index("5. Cheap plan-level over-engineering pass")
    end = SKILL_MD.index("6. Invoke `adversarial-plan-review`")
    assert start < end, "step 5 anchor must precede step 6 anchor"
    step5 = " ".join(SKILL_MD[start:end].split())  # SKILL.md wraps lines
    assert "not a stopping point" in step5
    assert "subagent through the Agent tool" in step5
    assert "invoke `ponytail:ponytail-review` on that diff" in step5
    assert "arrives as a tool result" in step5
    assert "Plan lint: <N> finding(s), <M> applied, <U> undecided" in step5


def test_skill_md_documents_tokens_block_and_timestamps() -> None:
    assert '"  Tokens:"' in SUMMARY_PY
    assert '"  Tokens: unavailable (' in SUMMARY_PY
    assert "telemetry.record_child(" in RUNNER_PY


def test_skill_md_wires_scope_drift_between_pr_and_phase4() -> None:
    """Ticket #521: the runner runs scope_drift.py once implementation has
    opened the PR, records the count fail-soft, and the result reaches the
    Phase 6 prompt and the terminal summary."""
    assert "Files changed outside the plan:" in SKILL_MD
    assert "Scope drift:    " in SUMMARY_PY
    phase3 = RUNNER_PY[
        RUNNER_PY.index("def _phase3") : RUNNER_PY.index("def _review_log_dirs")
    ]
    assert phase3.index("_implement(ctx)") < phase3.index("scope_drift.py")
    assert "record_scope_drift" in phase3
    assert '"unavailable"' in RUNNER_PY
    assert '"status": "warning"' in SKILL_MD


def test_terminal_summary_delegates_to_summary_py() -> None:
    start = SKILL_MD.index("## Terminal summary")
    end = SKILL_MD.find("\n## ", start + 1)
    section = SKILL_MD[start : end if end != -1 else len(SKILL_MD)]
    assert len(section.splitlines()) <= 25
    assert "summary.py" in section
    assert "Summary unavailable — see .context/runs/" in section
    assert SKILL_MD.count("record-note") >= 8
    assert "Working-set (total)" not in SKILL_MD
    keys = set(re.findall(r"--key (\w+)", SKILL_MD))
    runner_keys = {
        "context_builder",
        "sibling_2a",
        "sibling_2b",
        "acceptance_test",
        "web_check",
        "ci",
        "merge_state",
        "pr_ready",
        "split_estimate_loc",
        "split_threshold",
        "plan_estimate_loc",
        "final_diff_loc",
        "size_over",
    }
    assert all(f'"{k}"' in RUNNER_PY for k in runner_keys)
    assert keys <= run_state.NOTE_KEYS, keys - run_state.NOTE_KEYS
    assert keys | runner_keys == run_state.NOTE_KEYS, run_state.NOTE_KEYS - keys


def test_phase2_structure_lint_precedes_ponytail_pass() -> None:
    """Step 5.0 (#523) must run the deterministic plan_lint.py before the
    ponytail pass, record the count, and name the skipped-line fallback."""
    text = " ".join(SKILL_MD.split())
    line = text.index("Plan lint (structure): <N> finding(s), <M> fixed")
    assert line < text.index("5. Cheap plan-level over-engineering pass")
    assert "plan_lint.py" in text
    assert "record-plan-lint --run-dir" in text
    assert "Plan lint (structure): skipped" in text


def test_phase6_downgrades_unverified_met_rows_and_records_acceptance() -> None:
    """Ticket #520: a Met row must be re-run by verify_probes.py; without a
    passing probe it renders `Partial (unverified: ...)`, and the counts land
    in run.json via record-acceptance (never in phase_state.phase6)."""
    assert (
        '"pattern-present" | "pattern-absent" | "file-exists" | "test-passes"'
        in SKILL_MD
    )
    assert "verify_probes.verify" in RUNNER_PY
    assert "Partial (unverified: no probe)" in RUNNER_PY
    assert "run_state.record_acceptance" in RUNNER_PY
    assert "PROBES_BEGIN" in SKILL_MD


def test_skill_md_invokes_helper_scripts_via_plugin_root() -> None:
    assert "<base_dir>" not in SKILL_MD
    assert not re.search(r"<[a-z_]+_path>", SKILL_MD)
    assert "Use the Read tool to confirm" not in SKILL_MD
    calls = re.findall(r"python3 (\S+\.py)", SKILL_MD)
    assert calls
    assert all(c.startswith('"${CLAUDE_PLUGIN_ROOT}/scripts/') for c in calls), calls
    inserts = re.findall(r"sys\.path\.insert\(0,\s*['\"]([^'\"]*)['\"]\)", SKILL_MD)
    assert len(inserts) == SKILL_MD.count("sys.path.insert"), inserts
    assert all(p == "${CLAUDE_PLUGIN_ROOT}/scripts" for p in inserts), inserts
    assert (
        '"${CLAUDE_PLUGIN_ROOT}/scripts/breakdown.py" --decide --gate-file' in SKILL_MD
    )
    for stale in (
        "resolved in Phase 5",
        "the sub-agent has no skill base-directory context",
        "Base directory for this skill",
    ):
        assert stale not in SKILL_MD, stale


def test_skill_md_keeps_context_builder_redaction_fail_closed() -> None:
    assert "Redaction failed:" in RUNNER_PY


def test_skill_md_uses_telemetry_start_end_without_warning_wrappers() -> None:
    """#556: no hand-rolled timing and no per-call `|| echo "Warning` wrappers
    (the scripts fail soft themselves); the runner records child telemetry."""
    assert not re.search(r"\|\|\s*(echo|printf)\s+[\"']?[Ww]arn", SKILL_MD)
    assert "time.monotonic" not in SKILL_MD
    assert "record-call" not in SKILL_MD
    lines = SKILL_MD.splitlines()
    start = lines.index("## Launch the runner (Phases 3-6)")
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("## "))
    assert end - start <= 25
    for purpose in (
        "adversarial_review",
        "phase5_reviewer",
        "phase5_fixer",
        "acceptance",
        "acceptance_persistence",
        "web_check",
    ):
        assert f'"{purpose}"' in RUNNER_PY, purpose
    step3 = SKILL_MD[SKILL_MD.index("## Step 3") : SKILL_MD.index("## Phase-file loop")]
    assert '"status": "warning"' in step3 and "exits non-zero" in step3
    assert "since it's wrapped" not in SKILL_MD
    web_check = (pathlib.Path(__file__).parent.parent / "web_check.py").read_text()
    assert "except RuntimeError:" in web_check
    assert "label lookup failed; checking anyway." in web_check
    assert '_note(ctx, "warning", str(gate["warning"]))' in RUNNER_PY
    for a, b in zip(lines, lines[1:], strict=False):
        if a.rstrip().endswith("\\"):
            assert not b.lstrip().startswith('python3 "${CLAUDE_PLUGIN_ROOT}'), a


def test_phase5_is_driven_by_loop_tier_start_and_report() -> None:
    """#566: Phase 5's tier/escalation/recording state machine lives in
    loop_tier.py start/report (#565); the runner calls them."""
    section = _section(SKILL_MD, "## Phase 5 —")
    assert len(section.splitlines()) <= 150
    assert "loop_tier" not in section
    assert "loop_tier.start," in RUNNER_PY
    assert "loop_tier.report," in RUNNER_PY
    assert "initial-tier" not in SKILL_MD
    assert "record-loop-decision" not in SKILL_MD
    assert "Loop review stopped at the round cap" in RUNNER_PY
    assert '"full-review" in (record.get("flags") or [])' in RUNNER_PY
    assert '"phase5_reviewer"' in RUNNER_PY


_SKILL_DIR = pathlib.Path(__file__).parent.parent.parent / "skills" / "ticket-pickup"


def _section(text: str, heading: str) -> str:
    start = text.index(f"\n{heading}") + 1
    end = text.find("\n## ", start)
    return text[start:] if end == -1 else text[start:end]


def test_skill_md_dispatches_phases_1_to_3_to_phase_files() -> None:
    skill = (_SKILL_DIR / "SKILL.md").read_text()
    assert "${CLAUDE_SKILL_DIR}/phases/" in skill
    assert "current-phase" in skill
    assert "--base <ref>" in skill
    for n in (1, 2, 3):
        assert not re.search(rf"^## Phase {n}\b", skill, re.MULTILINE), n
    phase4 = _section(SKILL_MD, "## Phase 4")
    assert "adversarial-review:adversarial-review" in phase4
    assert "--base <pr_base>" in phase4
    assert '"phase4"' in RUNNER_PY
    assert "replace each `{CLAUDE_PLUGIN_ROOT}` placeholder" in _section(
        skill, "## Phase-file loop"
    )


def test_phase_file_script_calls_use_plugin_root() -> None:
    phase_files = sorted((_SKILL_DIR / "phases").glob("*.md"))
    assert phase_files
    for path in phase_files:
        text = path.read_text()
        for m in re.finditer(r'python3 "', text):
            assert text.startswith('"${CLAUDE_PLUGIN_ROOT}/scripts/', m.end() - 1), (
                path.name,
                text[m.start() : m.start() + 60],
            )


def test_skill_documents_ticket_source_flags() -> None:
    skill = (_SKILL_DIR / "SKILL.md").read_text()
    phase1 = (_SKILL_DIR / "phases" / "phase-1.md").read_text()
    assert "`--source <github\\|jira>`" in skill
    assert skill.count("--ticket-source <source>") == 2
    assert "Error: --source must be github or jira." in skill
    assert "looks like a Jira key. Pass --source jira to read it from Jira." in skill
    assert "with --source jira the ticket must be a Jira key" in skill
    assert "--source <source>" in phase1
    assert "was not written.\n<error>" in phase1
    assert "ticket claim skipped: not supported for Jira yet" in phase1
