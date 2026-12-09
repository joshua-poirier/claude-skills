# Failure Modes Reference

This file documents every error condition the adversarial-plan-review plugin may encounter and the exact action taken in response. The `adversarial-plan-review` controller skill is the authoritative source for this behaviour — see `skills/adversarial-plan-review/SKILL.md`.

Each entry has a **Condition** (what triggers it) and an **Action** (what the plugin does).

---

## 1. Plan File Not Found or Not Readable

**Condition:** `test -f "<plan-file>"` or `test -r "<plan-file>"` fails (Step 2).

**Action:** Fail immediately:

```
Error: plan file not found or not readable: '<plan-file>'
Ensure the path is correct and the file is readable, then retry:
  /adversarial-plan-review <plan-file> [--ticket N] [--dry-run] [--reviewers list] [--allow-large] [--skip-below loc]
```

Do not attempt to continue.

**Empty or structurally degenerate plan file:** Step 2 checks only that the
path is a regular, readable file (`test -f` / `test -r`) — it never reads the
plan, which is passed to every agent by path. A zero-byte file or one with no
headings/no `**Goal:**` line passes this check and the run proceeds normally
through Steps 3-6 and all four phases. There is no separate content-validation
branch: whatever happens next is determined entirely by how each dispatched
agent responds to the sparse file it Reads from `plan.path` (e.g.
`reviewer-completeness` would be expected to flag the plan itself as
incomplete). This is not a designed failure-handling path —
just the documented consequence of Step 2's check being existence/readability
only.

---

## 2. Ticket Fetch Fails

**Condition:** `gh issue view <number> --json title,body` fails (network error, invalid number, no GitHub auth) when `--ticket` was passed (Step 3).

**Action:** Warn and continue with `ticket_context = null`:

```
Warning: could not fetch ticket #<number>: <error>
Proceeding without ticket context.
```

Do not abort. `completeness` simply skips ticket-based cross-checks.

---

## 3. Model Resolution Fails

**Condition:** `resolve_model.py` exits non-zero or prints unparseable JSON (Step 4).

**Action:** Fail-open — warn and use built-in defaults:

```
Warning: resolve_model failed: <error>; using built-in default models.
```

Set `models_resolved` to the built-in defaults and `config_warnings = []`. Record `models_resolution_source = "default-fallback"`. The run proceeds normally.

---

## 4. Working-Tree Integrity Guard Malfunction

**Condition:** `integrity_guard.py snapshot` or `diff` exits non-zero, or prints unparseable output.

**Action:** Fail-open — this is a guard malfunction (transient git index lock, empty repo), not evidence of a violation:

```
Warning: working-tree integrity guard failed (<error>); proceeding without this check for <agent-name>.
```

Do not abort the run over the guard's own failure.

---

## 5. Working-Tree Integrity Violation Detected

**Condition:** The guard's `diff` reports `"violated": true` after any of the five bracketed dispatch sites (estimator, triage, the Phase 2 batch, meta-critic, plan-reviser).

**Action:** Stop the run immediately — do not read or act on the agent's output, do not proceed to the next phase, do not attempt automatic cleanup:

```
Error: working-tree integrity violation after dispatching <agent-name>.
<reasons>
...
```

Emit a durable run-metrics record with `outcome = "integrity-violation"`, `detail.violated_agent`, and `detail.integrity_reasons` (see `output-schema.md` §6). See claude-skills#422.

---

## 6. Estimator Fails or Fails Validation

**Condition:** The estimator returns no parseable JSON, or its output does not conform to §7 of `output-schema.md`, or `estimated_loc_total` does not equal the sum of `tasks[].estimated_loc`.

**Action:** Fail-open — warn and proceed ungated:

```
Warning: estimator returned no parseable output. Proceeding without the change-size gate (fail-open).
Estimate unavailable — proceeding ungated.
```

Set `estimate = null`, `gated = false`, `overridden = false`, `estimator_failed = true`. Skip straight to Phase 1 — the change-size gate below does not apply.

**Same fail-open treatment** applies when the `gate.py` CLI exits non-zero or prints unparseable output (it validates the estimate itself).

---

## 7. Change-Size Gate Fires (`decompose-required`)

**Condition:** `evaluate_gate` returns `gated: true` (estimated LOC ≥ 300 and `--allow-large` was not passed).

**Action:** Stop before Phase 1 runs. Print the `## Change-Size Gate — decompose-required` block with split candidates sorted by `estimated_loc` descending, and the re-run command with `--allow-large` added. Emit a run-metrics record with `outcome = "decompose-required"`, `agent_dispatches = 1` (the estimator only).

---

## 8. Triage Returns No Parseable Output

**Condition:** `reviewer-triage` returns no JSON or an error.

**Action:** Warn and set `triage_output = null`, `triage_findings = []`:

```
Warning: reviewer-triage returned no parseable output. Proceeding without triage findings.
The `completeness` reviewer will not receive triage context (other Phase 2 specialists do not use triage_findings).
```

The run continues into Phase 2 normally.

---

## 9. A Phase 2 Specialist Reviewer Returns No Parseable Output

**Condition:** One of `completeness | feasibility | alternatives | scope | risk` returns no parseable JSON, errors, or times out without returning (an agent dispatch that never returns is treated identically to one that returns unparseable output — there is no separate timeout condition or longer wait).

**Action:** Warn and add the reviewer to `skipped_reviewers`; exclude it from curation:

```
Warning: reviewer-<name> returned no parseable output and will be excluded from curation.
```

The round continues with the remaining reviewers' output. Unlike `adversarial-review`, there is no repair-retry and no `blocked`/`incomplete`/`degraded` distinction — this is a single-round process with a simpler skip-and-continue behavior.

---

## 10. Empty Findings Guard

**Condition:** `meta-critic` returns `curated_issues: []` (nothing to curate).

**Action:** Write `ledger.json` as `[]`, print `No findings this run. Plan looks good.`, and skip Phase 4 entirely. This is terminal regardless of `--dry-run`. Emit a run-metrics record with `outcome = "no-findings"`.

---

## 11. `--dry-run` Exit

**Condition:** `--dry-run` was passed on the command line.

**Action:** Stop after Phase 3 — do not dispatch the plan-reviser:

```
Dry run complete. Plan file was not modified.
Findings written to .adversarial-plan-review/ledger.json
```

Emit a run-metrics record with `outcome = "dry-run"`.

---

## 12. Plan-Reviser Missing Verdicts

**Condition:** One or more curated issue `id`s in `ledger.json` have no matching `issue_id` in the plan-reviser's returned `verdicts[]`.

**Action:** Fail immediately — do not proceed:

```
Error: plan-reviser did not return verdicts for the following issue(s):
  <id-1>: <title>
  <id-2>: <title>
Review the plan-reviser output and re-run to complete the revision.
```

---

## 13. Run-Metrics Write Fails

**Condition:** The `run_metrics.py::build_record`/`write_record` invocation exits non-zero.

**Action:** Best-effort — warn and continue, do not fail the run:

```
Warning: failed to write run-metrics log; continuing.
```

---

## 14. Plan Has No `**Goal:**` Header (`reviewer-scope` Input)

**Condition:** The plan file has no `**Goal:**` header line, so the controller has no text to extract as `plan.goal` for the `reviewer-scope` Phase 2 payload.

**Action:** The controller omits `plan.goal` from the `scope` payload, and `reviewer-scope` infers the goal from the plan's title and overview, saying in each `explanation` that the goal was inferred.

---

## 15. Ledger Build Fails (Unparseable Meta-Critic Output)

**Condition:** `build_ledger.py` exits non-zero, prints stdout that is not a JSON line, omits `total` or `by_severity`, or (when `total` > 0) names a `report` file that cannot be read. This is also how an unparseable meta-critic return surfaces: the controller writes that output verbatim to `meta-critic-output.json`, and `build_ledger.py` rejects it.

**Action:** Fail immediately — do not retry the meta-critic and do not proceed to Phase 4:

```
Error: could not build the ledger from meta-critic output.
<script stderr, if any>
```

No run-metrics record is emitted: the run has no terminal outcome in the `output-schema.md` §6 vocabulary.
