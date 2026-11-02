---
name: adversarial-plan-review
description: Use when the user invokes /adversarial-plan-review or asks to review an implementation plan.
---

## Overview

Full orchestrator for adversarial plan review. Owns all four phases: triage, parallel specialist review, meta-critic curation, and plan revision. Parses arguments → validates plan → resolves ticket context → initialises run state → dispatches all phases in sequence.

> For per-agent Must-do/Must-NOT-do contracts, see `references/contracts.md`. For catalogued error conditions, see `references/failure-modes.md`. For the QA-pass log convention, see `references/qa-log.md`.

**This is a single-round process.** Unlike code review, there is no convergence loop — each reviewer runs exactly once, meta-critic consolidates, and plan-reviser evaluates each finding.

---

## Step 1 — Parse arguments

| Argument | Type | Effect |
|----------|------|--------|
| `<plan-file>` | required positional | Path to the plan markdown file to review |
| `--ticket <number>` | optional | GitHub issue number; fetch context via `gh issue view` |
| `--dry-run` | optional flag | Stop after Phase 3 (no plan edits, no file writes by reviser) |
| `--reviewers <list>` | optional | Comma-separated subset of Phase 2 reviewers to run (e.g. `completeness,risk`) |
| `--allow-large` | optional flag | Bypass the Step 6 size gate; still estimate and record `overridden: true` when the plan would otherwise have gated |
| `--skip-below <loc>` | optional | Positive integer. If the Step 6 estimate is below `<loc>` LOC (estimator succeeded, plan not gated, `--allow-large` not passed), stop before Phase 1 with outcome `skipped-small` |

Valid `--reviewers` values: `completeness`, `feasibility`, `alternatives`, `scope`, `risk`.

If `--reviewers` is omitted, all five Phase 2 reviewers run.

`--skip-below` must match `^[1-9][0-9]*$` (so `060` and `+60` are rejected, and the stored value is always a valid JSON integer); otherwise fail immediately with `Error: --skip-below must be a positive integer (e.g. --skip-below 60).` and do not continue.

---

## Step 2 — Validate plan file

Check that `<plan-file>` is a regular file and is readable:

```bash
test -f "<plan-file>" && test -r "<plan-file>"
```

`test -f` ensures it is a regular file (not a directory or other special file); `test -r` ensures it is readable. If the check fails, **fail immediately** with this exact message:

```
Error: plan file not found or not readable: '<plan-file>'
Ensure the path is correct and the file is readable, then retry:
  /adversarial-plan-review <plan-file> [--ticket N] [--dry-run] [--reviewers list] [--allow-large] [--skip-below loc]
```

Do not attempt to continue after this failure.

If the check passes, read the file's full content into memory as `plan.content`.

---

## Step 3 — Resolve ticket context

Only applies when `--ticket <number>` is provided.

```bash
gh issue view <number> --json title,body
```

If the command succeeds, parse the JSON output and store as `ticket_context`:

```json
{
  "title": "string — GitHub issue title",
  "body": "string — GitHub issue body"
}
```

Store this object in memory as `ticket_context`. It will be included inline in the `completeness` reviewer dispatch payload only (see Phase 2 — only `completeness` accepts `ticket_context`). It is NOT passed to triage, meta-critic, or any other Phase 2 specialist.

If the command fails (e.g. network error, invalid number, no GitHub auth), **warn and continue**:

```
Warning: could not fetch ticket #<number>: <error>
Proceeding without ticket context.
```

Do not abort. Proceed with `ticket_context = null`.

---

## Step 4 — Initialise run state

Wipe the `.adversarial-plan-review/` directory first to prevent stale state from a prior run:

```bash
rm -rf .adversarial-plan-review && mkdir .adversarial-plan-review
```

Generate `run_id` as a UTC timestamp: `YYYYMMDDTHHmmss` (e.g. `20260510T143022`).

### Resolve models

Resolve the model to use for each agent this run. Reads `.adversarial-plan-review.yaml`
(optional; repo root) `models.*` overrides, deep-merged per-key with the built-in
defaults in `adversarial-plan-review/scripts/resolve_model.py`.

Substitute `<skill_base_dir>` with the "Base directory for this skill" absolute
path from your runtime context header. Invoke `resolve_model.py` directly as a
runnable script with the repo root as its one argument — mirroring
`adversarial-review`'s `parse_config.py` invocation in
`review-loop-controller/SKILL.md` Step 2 — rather than an inline `python3 -c`
heredoc: this avoids splicing `<repo_root>` into a Python string literal, and
the wiring is pinned by `tests/test_resolve_model_wiring.py` (Task 2):

```bash
repo_root=$(git rev-parse --show-toplevel) || exit 1
result=$(python3 "<skill_base_dir>/../../scripts/resolve_model.py" "$repo_root")
```

Best-effort, fail-open: if this command exits non-zero or `result` is
unparseable JSON, warn — `Warning: resolve_model failed: <error>; using
built-in default models.` — and set `models_resolved` to the built-in defaults
(`estimator: haiku`, `triage: haiku`, `completeness: sonnet`,
`feasibility: sonnet`, `alternatives: sonnet`, `scope: sonnet`, `risk: sonnet`,
`plan_reviser: sonnet`, `meta_critic: opus`) and `config_warnings = []`. A
models-resolution hiccup should not block the review the way an unreadable
multi-key config would elsewhere (see `adversarial-review`'s `parse_config`
abort behavior) — this script resolves only the `models` block. Note this
fallback is not a no-op for every agent: today's frontmatter pins dated
snapshots for `estimator` and `triage` (`claude-haiku-4-5-20251001`) and
`meta-critic` (`claude-opus-4-7`), not the generic tier aliases
(`haiku`/`opus`) `DEFAULT_MODELS` uses. Moving those three agents from a
fixed, reproducible snapshot to a floating tier alias that can drift as
Anthropic ships new default snapshots behind it is a deliberate, accepted
behavior change for this ticket, made in exchange for having the resolved
model recorded in `run.json` on every run. Widening
`DEFAULT_MODELS`/`_VALID_MODEL_NAMES` to also accept dated snapshot strings
(preserving today's exact pins) was considered and rejected as unnecessary
weight the ticket does not require.

Otherwise, parse `result` as JSON. If `config_warnings` is a non-empty list,
print each entry before continuing — each names a `models.*` key the operator
set to an invalid value, which the script silently replaced with its built-in
default.

Record whether this step succeeded or fell back: set
`models_resolution_source` to `"config"` if the command above exited zero
with parseable JSON, or `"default-fallback"` if it did not. Keep
`models_resolved`, `config_warnings`, and `models_resolution_source` in scope
for the rest of this run — the first is included verbatim as the
`models_resolved` field in `run.json` below, and all three are folded into
the durable run-metrics `detail` object (see the new step added to "## Emit
run metrics" below).

Write `.adversarial-plan-review/run.json`:

```json
{
  "run_id": "<YYYYMMDDTHHmmss>",
  "plan_path": "<resolved absolute path to plan file>",
  "started_at": "<ISO-8601 UTC timestamp with trailing Z, e.g. 2026-05-10T14:30:22Z>",
  "mode": "apply | dry-run",
  "current_round": 1,
  "max_rounds": 1,
  "reviewers": ["completeness", "feasibility", "alternatives", "scope", "risk"],
  "allow_large": false,
  "skip_below": null,
  "models_resolved": {
    "estimator": "haiku",
    "triage": "haiku",
    "completeness": "sonnet",
    "feasibility": "sonnet",
    "alternatives": "sonnet",
    "scope": "sonnet",
    "risk": "sonnet",
    "plan_reviser": "sonnet",
    "meta_critic": "opus"
  }
}
```

Set field values from parsed arguments:

- `run_id`: current UTC time formatted as `YYYYMMDDTHHmmss`
- `plan_path`: absolute (not relative) path to the plan file
- `started_at`: ISO-8601 UTC timestamp with trailing `Z` (e.g. `2026-05-10T14:30:22Z`)
- `mode`: `"dry-run"` if `--dry-run` was passed, otherwise `"apply"`
- `reviewers`: the `--reviewers` list if provided, otherwise `["completeness", "feasibility", "alternatives", "scope", "risk"]`
- `current_round` and `max_rounds`: always `1`
- `allow_large`: `true` if `--allow-large` was passed, else `false`
- `skip_below`: the `--skip-below` integer if passed, else `null`
- `models_resolved`: the object computed in "### Resolve models" above

Also initialise `agent_dispatches = 0` — a session-local integer incremented by
1 immediately before each Agent dispatch this orchestrator makes (the estimator,
the triage agent, each Phase 2 specialist reviewer, the meta-critic, and the
plan-reviser). It is written to the run-metrics record at the terminal exit.

---

## Step 5 — Ensure `.adversarial-plan-review/` is gitignored

```bash
grep -qF '.adversarial-plan-review/' .gitignore 2>/dev/null || echo '.adversarial-plan-review/' >> .gitignore
```

Run on every invocation (not just first), in case `.gitignore` was modified between runs. The `.adversarial-plan-review/` directory holds intermediate reviewer outputs and must never enter version history.

---

## Working-tree integrity guard

`estimator`, `reviewer-triage`, the five Phase 2 specialist reviewers, and `meta-critic` are `tools: Read`, JSON-in/JSON-out agents; `plan-reviser` is `tools: Read, Edit` scoped to the plan file only. None of them has any legitimate reason to run `git`, create a commit, create a worktree, or write/stage files outside the gitignored `.adversarial-plan-review/` scratch directory (plan-reviser's single exception: the plan file itself). claude-skills#422 recorded two incidents where a dispatched agent of this shape ignored its declared `tools:` restriction, executed `git`/`pytest`, wrote and committed code, and created its own worktree and branch. This guard cannot prevent that harness-level failure, but it can detect it immediately after it happens, before the run trusts the agent's returned output or moves on to the next phase.

Every dispatch of one of the agents named above (Step 6, Phase 1, the Phase 2 batch, Phase 3, Phase 4) is bracketed by this check. Substitute `<skill_base_dir>` with the "Base directory for this skill" absolute path from your runtime context header, same as elsewhere in this file.

**Immediately before dispatching:**

```bash
python3 "<skill_base_dir>/../../scripts/integrity_guard.py" snapshot > .adversarial-plan-review/integrity-before.json
```

**Immediately after the agent(s) return — before reading or acting on their output:**

```bash
python3 "<skill_base_dir>/../../scripts/integrity_guard.py" snapshot > .adversarial-plan-review/integrity-after.json
python3 "<skill_base_dir>/../../scripts/integrity_guard.py" diff .adversarial-plan-review/integrity-before.json .adversarial-plan-review/integrity-after.json
```

The guard fingerprints HEAD, the checked-out branch, the worktree list, and `git status --porcelain` — so it catches uncommitted writes and staged changes, not just commits and worktrees. At the Phase 4 plan-reviser site **only**, append `--exclude "<plan_path>"` (the plan path relative to the repo root, exactly as git prints it in `git status --porcelain`) to the `diff` command — the plan file is the reviser's one legitimate write, and every other status change must still trip the guard. No other dispatch site gets an `--exclude`: the read-only agents have no legitimate writes at all.

**Fail-open on the guard's own failure.** If either `snapshot` or `diff` exits non-zero, or prints output that is not parseable JSON, that is a guard malfunction (a transient git index lock, an empty repo, a future change to `git worktree list --porcelain` output) — not evidence of a violation. Warn — `Warning: working-tree integrity guard failed (<error>); proceeding without this check for <agent-name>.` — and continue, the same fail-open pattern `resolve_model`/the estimator use elsewhere in this file. Do not abort the run over the guard's own failure.

Otherwise, parse the printed JSON. If `"violated"` is `true`, **stop the run immediately** — do not read or act on the agent's returned output, do not proceed to the next phase, and do not attempt any automatic cleanup (the mutated git state may be the only record of what the rogue agent did; discarding it without the operator's own review risks destroying evidence or unrelated in-progress work). Print, substituting `<agent-name>` with the name(s) of the agent(s) just dispatched and `<reasons>` with the `reasons` array from the diff output, one per line:

```
Error: working-tree integrity violation after dispatching <agent-name>.
<reasons>

This agent is scoped to read-only/JSON output and has no legitimate reason
to modify git state. This matches a known harness issue where declared
`tools:` restrictions are not enforced for some subagent dispatches — see
https://github.com/Lubricate-AI/claude-skills/issues/422.

If you ran any `git` command yourself while this dispatch was in flight,
the change(s) above may be yours, not the agent's — check your own shell
history first. Otherwise, inspect the change(s) above (`git log`, `git
worktree list`, `git branch`) before deciding how to proceed. Do not
re-run until you have reviewed and cleaned up.
```

Emit a durable run-metrics record for this exit via "## Emit run metrics", `outcome = "integrity-violation"`, with `detail` extended by two fields: `violated_agent` (the `<agent-name>` value substituted above) and `integrity_reasons` (the `reasons` array from the diff output). This is not a pre-flight abort — by the time any of these five sites runs, Step 4 has already written `run.json` and incremented `agent_dispatches`, the same lifecycle point where the Step 6 gate's own `decompose-required` exit already emits a record. Silently dropping this one would make it the only terminal exit past Step 4 with no durable trace — on the one outcome this whole plan exists to make loud.

This check runs regardless of `--dry-run`.

---

## Step 6 — Change-size estimation & gate

Step 6 runs unconditionally, regardless of `--dry-run` — the gate is evaluated before Phase 1, while `--dry-run` only changes what happens after Phase 3 (Phase 4 apply vs. dry-run exit). If the plan gates here, `decompose-required` takes precedence: the run stops before Phase 1 ever runs, so there is nothing left for `--dry-run` to affect and no conflict between the two outcomes.

**Progress signal.** Before dispatching the estimator, emit:

```
Estimating change size (<models_resolved.estimator, title-cased>)…
```

Increment `agent_dispatches` by 1 before dispatching the estimator.

Dispatch `adversarial-plan-review:estimator` as a **foreground** agent using model `models_resolved.estimator` (pass explicitly as the Agent tool's `model` parameter, resolved in Step 4 — the agent's frontmatter no longer declares a model).

Apply the Working-tree integrity guard (see "## Working-tree integrity guard") immediately before this dispatch.

Payload:

```json
{
  "plan": { "path": "<plan_path>", "content": "<plan.content>" }
}
```

Wait for the agent to return.

Apply the Working-tree integrity guard (see "## Working-tree integrity guard") immediately after the agent returns, before validating its output below; substitute `<agent-name>` = `estimator`.

### Estimator failure — fail open

Before evaluating the gate, validate the estimator's output: it must be parseable JSON conforming to §7 of `output-schema.md`, and `estimated_loc_total` must equal the sum of `tasks[].estimated_loc`. Treat a schema violation or sum mismatch identically to "no parseable JSON or errors" below.

If the agent returns no parseable JSON or errors (including a failed validation above), warn:

```
Warning: estimator returned no parseable output. Proceeding without the change-size gate (fail-open).
```

Set `estimate = null`, `gated = false`, `overridden = false`, `skipped = false`, `estimator_failed = true`. Print:

```
Estimate unavailable — proceeding ungated.
```

Skip directly to Phase 1 (the block below does not apply).

### Evaluate the gate

If the estimator succeeded, invoke `evaluate_gate` directly — do not restate its decision logic — using `estimated_loc = estimate.estimated_loc_total`, the fixed `threshold = 300`, `allow_large = run.json allow_large`. This matches the `run_metrics.py` invocation pattern used in "## Emit run metrics" below: pass `estimated_loc` and `allow_large` as a JSON object over stdin rather than substituting them into the Python source, since both values can carry attacker-influenced content (the estimate is LLM output derived from plan content, which may include untrusted ticket text). Substitute `<allow_large>` as the JSON boolean `run.json` stores it as (`true`/`false`) — `json.loads` parses it directly. Substitute `<skip_below>` as the JSON value `run.json` stores (a bare integer or `null`). Substitute `<estimated_loc_total>` as a **bare integer literal** (e.g. `340`), never the raw estimator field verbatim: the heredoc body is inert against expansion but not against its own delimiter, so a substituted value containing a line equal to `JSON` would terminate the heredoc early and hand the remainder to the shell. If the value is not a plain integer, treat it as an estimator failure per the section above.

```bash
python3 -c "
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path('<skill_base_dir>').parent.parent / 'scripts'))
from gate import evaluate_gate, evaluate_skip
params = json.loads(sys.stdin.read())
result = evaluate_gate(
    estimated_loc=params['estimated_loc'],
    threshold=300,
    allow_large=params['allow_large'],
)
result['skipped'] = evaluate_skip(
    estimated_loc=params['estimated_loc'],
    skip_below=params['skip_below'],
    gated=result['gated'],
    allow_large=params['allow_large'],
)
print(json.dumps(result))
" <<'JSON'
{"estimated_loc": <estimated_loc_total>, "allow_large": <allow_large>, "skip_below": <skip_below>}
JSON
```

Parse the printed JSON for `gated`, `overridden`, and `skipped`; if the result has no boolean `skipped` key, treat `skipped` as false (fail toward reviewing). Best-effort: if the command exits non-zero or prints unparseable output, treat this identically to an estimator failure — see "Estimator failure — fail open" above. Otherwise set `estimator_failed = false`.

### If gated: `decompose-required` terminal state

Print, with `tasks` sorted by `estimated_loc` descending:

```
## Change-Size Gate — decompose-required
Run: <run_id> | Plan: <plan_path>
Estimated LOC: <estimated_loc_total> ≥ threshold <threshold>

### Split candidates (largest first)
- <task> — ~<estimated_loc> LOC (<file1>, <file2>, ...)
[repeat for each task, descending by estimated_loc]

This plan exceeds the size threshold for reliable single-pass review. Split it
into smaller plans/PRs, or re-run with an explicit override:

Re-run with override: /adversarial-plan-review <plan_path> [--ticket <N>] --allow-large
```

**Re-run command construction rules:** include `--ticket <N>` only if `--ticket` was passed this run; preserve any `--reviewers <list>` the user passed; preserve `--dry-run` if it was passed this run. All other flags from the gated run are carried through verbatim except `--allow-large`, which is added (it was necessarily absent or the run would not have gated).

Do not run Phases 1-4. Emit run metrics per "## Emit run metrics" (outcome = `decompose-required`). Stop here.

### If skipped: `skipped-small` terminal state

If `skipped` is true, print exactly:

```
Plan review skipped: estimated <estimated_loc_total> LOC is below --skip-below <skip_below>.
```

Do not run Phases 1-4. Emit run metrics per "## Emit run metrics" (outcome = `skipped-small`). Stop here.

The skip trusts the estimator's LLM-derived LOC estimate, which is computed from plan content that may include untrusted ticket text. The mitigation is the caller's, not this step's: `/ticket-pickup` passes `--skip-below` only for `standard`-profile tickets, and Phases 4-6 of that workflow still review the implemented diff.

### Else (neither gated nor skipped): proceed

Print one line:

```
Estimate: <estimated_loc_total> LOC (threshold <threshold>)<, override applied — omit when not overridden>. Proceeding.
```

Continue to Phase 1.

---

## Phase 1 — Triage

**Progress signal — phase start.** Before dispatching the triage agent, emit this line to the terminal:

```
Phase 1 / 4 — triage (<models_resolved.triage, title-cased>)…
```

Increment agent_dispatches by 1 before dispatching triage.

Dispatch `adversarial-plan-review:reviewer-triage` as a **foreground** agent using model `models_resolved.triage` (pass explicitly as the Agent tool's `model` parameter — the agent's frontmatter no longer declares a model).

Apply the Working-tree integrity guard (see "## Working-tree integrity guard") immediately before this dispatch.

Pass to the agent exactly this input shape (per `reviewer-triage.md`):

```json
{
  "plan": {
    "path": "<plan_path>",
    "content": "<plan.content>",
    "round": 1
  },
  "round": 1
}
```

Do NOT pass `ticket_context` — the triage agent's input contract does not include it.

Wait for the agent to return before proceeding.

Apply the Working-tree integrity guard (see "## Working-tree integrity guard") immediately after the agent returns, before storing its output below; substitute `<agent-name>` = `reviewer-triage`.

Store the returned JSON as `triage_output`. If the agent returns no JSON or an error, warn and set `triage_output = null`:

```
Warning: reviewer-triage returned no parseable output. Proceeding without triage findings.
The `completeness` reviewer will not receive triage context (other Phase 2 specialists do not use triage_findings).
```

### Derive triage_findings

If `triage_output` is null, set `triage_findings = []`.

Otherwise, derive `triage_findings` by mapping each triage issue:

```
triage_findings = triage_output.issues.map(i => ({
  section: i.location.section,
  note:    i.title + ": " + i.explanation
}))
```

This `triage_findings` array (shape `[{section, note}]`) is the transformed representation that downstream phases receive — not the raw triage JSON. The controller embeds it as the `triage_findings` field in the `completeness` Phase 2 dispatch payload and the Phase 3 meta-critic dispatch payload. Other Phase 2 specialists do not receive `triage_findings` (their input contracts do not include it).

**Progress signal — phase end.** After deriving `triage_findings`, emit this line to the terminal, substituting `<N>` with `len(triage_findings)` (the count of derived triage findings; `0` when triage was skipped or returned no parseable output):

```
Triage complete. <N> structural findings.
```

Always print the literal word `findings` regardless of `<N>` (do not pluralize or singularize).

---

## Phase 2 — Specialist reviewers

Dispatch all configured specialist reviewers **in parallel**; each dispatch passes `model=models_resolved.<reviewer>` explicitly as the Agent tool's `model` parameter (e.g. `models_resolved.completeness` for the `completeness` dispatch) — resolved in Step 4; the agent's frontmatter no longer declares a model. All five default to `sonnet`; override individually via `.adversarial-plan-review.yaml`.

Increment agent_dispatches by 1 per specialist reviewer dispatched.

The configured list is the `reviewers` field from `run.json` (set from `--reviewers` arg or default all-five).

**Progress signal — phase start.** Before dispatching the parallel reviewers, emit this line to the terminal. Substitute `<N>` with the number of configured reviewers (`len(reviewers)`) and `<list>` with those reviewer names joined by `, ` (comma + space) in configured order:

```
Phase 2 / 4 — dispatching <N> specialist reviewer(s) in parallel: <list>. Waiting for results…
```

Keep the literal `reviewer(s)` suffix regardless of `<N>`. Example with the default five reviewers: `Phase 2 / 4 — dispatching 5 specialist reviewer(s) in parallel: completeness, feasibility, alternatives, scope, risk. Waiting for results…`

Apply the Working-tree integrity guard (see "## Working-tree integrity guard") immediately before dispatching this batch — once, covering all configured reviewers together, not once per reviewer. Batch-level (not per-reviewer) is a deliberate choice, not an oversight: these reviewers are dispatched together in parallel in one message so they run concurrently; bracketing each individually would require a separate sequential before/after Bash pair per reviewer, which would serialize dispatches that are supposed to run in parallel. The attribution loss this trades away is called out explicitly below.

Reviewers and their agent names:

| Reviewer | Agent |
|----------|-------|
| `completeness` | `adversarial-plan-review:reviewer-completeness` |
| `feasibility` | `adversarial-plan-review:reviewer-feasibility` |
| `alternatives` | `adversarial-plan-review:reviewer-alternatives` |
| `scope` | `adversarial-plan-review:reviewer-scope` |
| `risk` | `adversarial-plan-review:reviewer-risk` |

Each agent has its own input contract. Construct each payload individually:

**`completeness`** — the only agent that receives `ticket_context` and `triage_findings`:

```json
{
  "plan": { "path": "<plan_path>", "content": "<plan.content>", "round": 1 },
  "ticket_context": "<ticket_context object; omit key entirely if null>",
  "triage_findings": "<triage_findings [{section, note}] from Phase 1>",
  "round": 1
}
```

**`feasibility`** — minimal shape:

```json
{
  "plan": { "path": "<plan_path>", "content": "<plan.content>", "round": 1 },
  "round": 1
}
```

**`risk`** — provisional schema; omits top-level `round`:

```json
{
  "plan": { "path": "<plan_path>", "content": "<plan.content>", "round": 1 }
}
```

**`alternatives`** — no `plan.round`:

```json
{
  "plan": { "path": "<plan_path>", "content": "<plan.content>" },
  "round": 1
}
```

**`scope`** — requires `plan.goal` instead of `plan.round`; extract the one-line text from the plan's `**Goal:**` header field:

```json
{
  "plan": { "path": "<plan_path>", "content": "<plan.content>", "goal": "<plan goal text>" },
  "round": 1
}
```

Do NOT include `prior_curated_issues_from_self` in any payload — this is a single-round run; omit the key entirely (do not pass an empty array).

Wait for **all** parallel agents to return before proceeding to Phase 3.

Apply the Working-tree integrity guard (see "## Working-tree integrity guard") immediately after all parallel agents return, before collecting their output below; substitute `<agent-name>` = the configured reviewer list (e.g. `completeness, feasibility, alternatives, scope, risk`). A batch-level violation cannot be attributed to a single reviewer — report the whole list; the operator narrows it down manually (`git log`, `git worktree list`) since the guard trades that precision for not serializing an otherwise-parallel phase (see the batch-level rationale at the dispatch step above).

Collect each agent's returned JSON as `specialist_outputs[reviewer_name]`. Track which reviewers failed to return parseable JSON in a `skipped_reviewers` list:

```
Warning: reviewer-<name> returned no parseable output and will be excluded from curation.
```

**Progress signal — phase end.** Once all parallel agents have returned (regardless of whether any were added to `skipped_reviewers`), emit this line to the terminal:

```
Specialist review complete.
```

---

## Phase 3 — Meta-critic curation

**Progress signal — phase start.** Before dispatching the meta-critic (and therefore before the `## Adversarial Plan Review — Findings` report is printed), emit this line to the terminal:

```
Phase 3 / 4 — meta-critic curation (<models_resolved.meta_critic, title-cased>)…
```

Increment agent_dispatches by 1 before dispatching the meta-critic.

Dispatch `adversarial-plan-review:meta-critic` as a **foreground** agent using model `models_resolved.meta_critic` (pass explicitly as the Agent tool's `model` parameter — the agent's frontmatter no longer declares a model).

Apply the Working-tree integrity guard (see "## Working-tree integrity guard") immediately before this dispatch.

Pass to the agent exactly this input shape (per `meta-critic.md`):

```json
{
  "round": 1,
  "plan": {
    "path": "<plan_path>",
    "content": "<plan.content>"
  },
  "triage_findings": "<triage_findings [{section, note}] from Phase 1>",
  "reviewer_outputs": [
    {
      "reviewer": "<name>",
      "issues": [...],
      "prior_issue_actions": "<pass through only if present in reviewer output; omit key if reviewer did not emit it>"
    }
  ],
  "skipped_reviewers": ["<names of reviewers that returned no parseable output>"]
}
```

`reviewer_outputs` is an **array** (one entry per reviewer that succeeded), not a map. Do NOT pass `ticket_context` — meta-critic's input contract does not include it.

Wait for the agent to return before proceeding.

Apply the Working-tree integrity guard (see "## Working-tree integrity guard") immediately after the agent returns, before assigning IDs below; substitute `<agent-name>` = `meta-critic`.

### APR ID assignment

After meta-critic returns its `curated_issues[]`, assign a stable ID to each issue. Sort by decreasing severity (critical first, then high, medium, low, info). Within the same severity tier, preserve the order returned by meta-critic. Assign IDs in that sorted order:

```
APR-<run_id>-<seq>
```

Where `<seq>` is a zero-padded 3-digit integer starting at `001` (e.g. `APR-20260510T143022-001`).

### Compute identity fields

For each curated issue, compute:

```
normalize(s)          = s.strip().replace(/\s+/g, " ")
raw_fp                = sha1(normalize(location.excerpt))
excerpt_fingerprint   = "sha1:" + raw_fp
canonical_key         = "sha1:" + sha1(location.section + "|" + root_cause_category + "|" + raw_fp)
```

Use `raw_fp` (bare hex, no prefix) in the `canonical_key` concatenation — not the stored `excerpt_fingerprint` string, which contains the `"sha1:"` prefix.

These are controller-only computations. Neither reviewers nor meta-critic emit them.

### Write `.adversarial-plan-review/ledger.json`

Write the APR-ID-assigned issues as a JSON array. Each element is a Curated Issue record per §4 of `adversarial-plan-review/references/output-schema.md`:

```json
[
  {
    "id": "APR-20260510T143022-001",
    "canonical_key": "sha1:<hex>",
    "root_cause_category": "<from meta-critic>",
    "severity": "critical | high | medium | low | info",
    "title": "<from meta-critic>",
    "explanation": "<from meta-critic>",
    "suggestion": "<from meta-critic>",
    "location": {
      "section": "<from meta-critic>",
      "excerpt": "<from meta-critic>",
      "excerpt_fingerprint": "sha1:<hex>"
    },
    "sources": [
      {"reviewer": "<name>", "source_issue_id": "<raw id>", "round": 1}
    ],
    "status": "open",
    "first_seen_round": 1,
    "last_seen_round": 1
  }
]
```

### Empty findings guard

If `curated_issues` is empty (meta-critic found nothing to curate), write `ledger.json` as `[]`, then print:

```
No findings this run. Plan looks good.
```

Skip Phase 4 entirely. Stop here. This is the terminal state regardless of whether `--dry-run` was passed — there is nothing to revise and the plan file was not modified, so the `--dry-run` exit message below does not apply.

Before stopping, emit run metrics per "## Emit run metrics" (outcome = no-findings).

### Print findings report

If there are one or more curated issues, print the following report to the user:

```
## Adversarial Plan Review — Findings
Run: <run_id> | Plan: <plan_path> | Mode: <mode>
<N> issues found

### Critical (<count>)
**<id>** | <root_cause_category> | <location.section>
> "<location.excerpt>"
**<title>**
<explanation>
Suggestion: <suggestion>
Sources: <reviewer1> (<source_issue_id>), <reviewer2> (<source_issue_id>)

[repeat for each critical issue]

### High (<count>)
[same format]

### Medium (<count>)
[same format]

### Low (<count>)
[same format]

### Info (<count>)
[same format]

---
### Per-Reviewer Breakdown
- triage: <N> issues raised (orientation context only — not independently curated)
- completeness: <N> issues raised → <M> curated
- feasibility: <N> issues raised → <M> curated
- alternatives: <N> issues raised → <M> curated
- scope: <N> issues raised → <M> curated
- risk: <N> issues raised → <M> curated

### Round Summary
<meta-critic's round_summary text>

---
Re-run: /adversarial-plan-review <plan_path> [--ticket <N>] [--dry-run] [--reviewers <list>]
```

**Re-run command construction rules:**
- Always include `<plan_path>`
- Include `--ticket <N>` only if `--ticket` was passed in this run
- Include `--dry-run` only if `--dry-run` was passed in this run
- For `--reviewers`: use the same reviewer list that was actually invoked this run (never expand it). Omit the flag entirely only if all five reviewers were invoked. Within the invoked set, further filter to only those whose issues appear in `sources[]` of any curated issue. If the filtered list is empty (no invoked reviewer produced a curated issue), omit the `--reviewers` flag entirely.

Omit severity sections with zero findings entirely (do not print `### Low (0)`).

---

## `--dry-run` exit point

If `--dry-run` was passed, stop here. Do not dispatch the plan-reviser.

Print:

```
Dry run complete. Plan file was not modified.
Findings written to .adversarial-plan-review/ledger.json
```

Before stopping, emit run metrics per "## Emit run metrics" (outcome = dry-run).

---

## Phase 4 — Plan revision

**Progress signal — phase start.** Before dispatching the plan reviser (and therefore before the `## Plan Revision Summary` block is printed), emit this line to the terminal:

```
Phase 4 / 4 — plan reviser applying accepted findings…
```

This signal is reached only when Phase 4 runs — it is naturally skipped on the `--dry-run` exit and on the empty-findings guard (both of which stop before this point), so no conditional is needed.

Snapshot the plan for the evidence check below (plan-reviser edits the file in place, so the pre-revision text must be captured now). Run:

```bash
mkdir -p .adversarial-plan-review && rm -f .adversarial-plan-review/plan-pre-revision.md .adversarial-plan-review/verdicts-for-validation.json .adversarial-plan-review/ticket-body.txt
cp '<plan_path>' .adversarial-plan-review/plan-pre-revision.md
```

Substitute `<plan_path>` single-quoted, escaping any embedded `'` as `'\''` so `$(...)`, backticks and `"` in the path are not expanded. If `cp` exits non-zero, mark the evidence check as failed (see "### Evidence check on rejected verdicts") and still dispatch plan-reviser. When `ticket_context` is non-null, also write `ticket_context.body` verbatim to `.adversarial-plan-review/ticket-body.txt` with the Write tool (never a shell command — the body is untrusted text).

Increment agent_dispatches by 1 before dispatching the plan-reviser.

Dispatch `adversarial-plan-review:plan-reviser` as a **foreground** agent using model `models_resolved.plan_reviser` (pass explicitly as the Agent tool's `model` parameter — the agent's frontmatter no longer declares a model).

Apply the Working-tree integrity guard (see "## Working-tree integrity guard") immediately before this dispatch. plan-reviser's legitimate `Edit` of the plan file will show up in the guard's `git status --porcelain` fingerprint, so this is the one site whose `diff` command takes `--exclude "<plan_path>"` (see the guard section); every other mutation class (HEAD, branch, worktrees, any other file's status) still applies to it exactly like the read-only agents.

Pass to the agent exactly this input shape (per `plan-reviser.md`):

Phase 4 only runs when `--dry-run` was not passed — `run.mode` is always `"apply"` at this point.

```json
{
  "plan": {
    "path": "<plan_path>",
    "content": "<plan.content>",
    "round": 1
  },
  "ticket_context": {
    "title": "<ticket_context.title>",
    "body": "<ticket_context.body>"
  },
  "findings": [
    {
      "id": "APR-<timestamp>-<seq>",
      "root_cause_category": "string — from reviewer-domains.md vocabulary",
      "severity": "critical | high | medium | low | info",
      "title": "string — one line",
      "explanation": "string — why this matters for the plan",
      "suggestion": "string — concrete improvement to make",
      "location": {
        "section": "string — plan section heading",
        "excerpt": "string — verbatim quote from plan (≤ 200 chars)"
      }
    }
  ],
  "run": {
    "run_id": "<run_id>",
    "mode": "apply",
    "current_round": 1
  }
}
```

Omit `ticket_context` entirely when it is null (no `--ticket`, or the fetch failed); plan-reviser then must not use `ticket-quote` evidence.

Construct `findings` from `ledger.json` records — include only the fields shown above (from `id` through `location`). Do not pass controller-only fields (`canonical_key`, `excerpt_fingerprint`, `status`, `first_seen_round`, `last_seen_round`).

Wait for the agent to return. The agent writes its own output to `.adversarial-plan-review/verdicts-round-1.json`; read verdicts from the agent's **return value**, not from that file.

Apply the Working-tree integrity guard (see "## Working-tree integrity guard") immediately after the agent returns, before the completeness check below; substitute `<agent-name>` = `plan-reviser`, and append `--exclude "<plan_path>"` to the `diff` command (this site's one legitimate write — see the guard section).

### Completeness check — fail-fast on missing verdicts

Cross-reference every `id` in `ledger.json` against `issue_id` in each element of `verdicts[]` in the agent's return value.

If any issue ID is missing a verdict, **fail immediately** with this exact message:

```
Error: plan-reviser did not return verdicts for the following issue(s):
  <id-1>: <title>
  <id-2>: <title>
Review the plan-reviser output and re-run to complete the revision.
```

Do not proceed if any verdict is missing.

### Evidence check on rejected verdicts

Warn-only: this check never blocks the run or re-dispatches plan-reviser. If the snapshot `cp` above failed, or plan-reviser's return value had no parseable `verdicts` array, skip straight to the failure handling below.

Write `{"verdicts": [...]}` — the `verdicts` array parsed from plan-reviser's **return value**, the same one the summary below is printed from — to `.adversarial-plan-review/verdicts-for-validation.json` with the Write tool. Then resolve the target repo root and run the validator. Substitute `<skill_base_dir>` as in "## Emit run metrics"; `<target_repo_root>` is the output of `git rev-parse --show-toplevel` in the reviewed repo (not the plugin root). Single-quote every substituted path, escaping embedded `'` as `'\''`. Include `--ticket-body` only when `ticket-body.txt` was written:

```bash
python3 '<skill_base_dir>/../../scripts/validate_verdicts.py' --verdicts .adversarial-plan-review/verdicts-for-validation.json --plan .adversarial-plan-review/plan-pre-revision.md [--ticket-body .adversarial-plan-review/ticket-body.txt] --repo-root '<target_repo_root>'
```

Parse the single JSON line and hold `verdict_detail` and `unsupported_rejections` for "## Emit run metrics". If `unsupported_rejections > 0`, print (ids = `verdict_detail` entries with `verdict == "rejected"` and `evidence_ok == false`, comma-joined):

```
Warning: <N> rejected verdict(s) without supporting evidence: <issue ids>
```

If the command exits non-zero (exit code 2 included) or its output is not parseable, print `Warning: could not validate verdict evidence; continuing.` and hold `verdict_detail = []`, `unsupported_rejections = null`.

### Print verdict summary

After confirming all verdicts are present, print:

```
## Plan Revision Summary
Run: <run_id> | Plan: <plan_path>

Accepted: <N> | Modified: <N> | Pushed-back: <N> | Deferred: <N>

### Per-Finding Verdicts

**<id>** [<verdict>] <title>
  <implementer_notes if verdict=accepted or modified>
  <justification if verdict=rejected or deferred>

[one entry per finding, in ID order]

---
Verdicts written to .adversarial-plan-review/verdicts-round-1.json
```

Use "Pushed-back" in the summary counts header (maps to the plan-reviser's `rejected` verdict value). Use the raw verdict value (`rejected`) in per-finding detail lines where the bracket notation `[<verdict>]` is used.

Then emit run metrics per "## Emit run metrics" (outcome = revised).

---

## Emit run metrics (durable log)

This is a shared step invoked from all six terminal exits (see "Emit routing"
below). It writes exactly one durable record per run to
`adversarial-plan-review-log/<run_id>.json` (committed by default; opt out by
gitignoring). Metrics-only; no plan content; never auto-committed.

Assemble the `detail` object from values already computed this run:

- `plan_path` (from `run.json`)
- `reviewers_configured` = the `reviewers` list from `run.json`
- `skipped_reviewers` = the `skipped_reviewers` list from Phase 2 (or `[]`)
- `triage_findings` = `len(triage_findings)` (0 if triage was skipped)
- `agent_dispatches`
- `issue_counts`: `total` = number of curated issues; `by_severity` = counts of
  `critical/high/medium/low/info` across curated issues (all `0` when none)
- `verdicts`: an object `{accepted, modified, rejected, deferred}` built from the
  plan-reviser verdict counts when Phase 4 ran; otherwise `null`
- `verdict_detail`, `unsupported_rejections`: on `revised` with a successful
  evidence check, the validator's `verdict_detail` list and its
  `unsupported_rejections` count; on `revised` where the evidence check failed,
  `[]` and `null`; on every other outcome, `[]` and `0`
- `gate`: `{ estimated_loc_total, threshold, allow_large, skip_below, gated, overridden, skipped, estimator_failed }` from Step 6 (present on every outcome, including `decompose-required`; the one exception is `integrity-violation` fired at either of the two Step 6 estimator guard checks above (before-dispatch or after-return), where the gate hasn't been computed yet — absent/`null` there. `integrity-violation` fired at any of the other four guard sites is unaffected, since Step 6 always completes before those run)
- `models_resolved` = the `models_resolved` object from `run.json`
- `config_warnings` = the `config_warnings` list computed in Step 4's
  "### Resolve models" (`[]` if none)
- `models_resolution_source` = the `models_resolution_source` value computed
  in the same step (`"config"` or `"default-fallback"`) — needed because a
  total `resolve_model.py` failure also sets `config_warnings = []`, which
  would otherwise be indistinguishable from a successful run with no invalid
  overrides

Pick `outcome`:

- `"no-findings"` — empty-findings guard fired (no curated issues)
- `"dry-run"` — `--dry-run` exit after Phase 3
- `"revised"` — Phase 4 completed
- `"decompose-required"` — Step 6 gate halted the run before Phase 1
- `"skipped-small"` — Step 6 skip halted the run before Phase 1
- `"integrity-violation"` — a Working-tree integrity guard trip at any of the five dispatch sites (see "## Working-tree integrity guard")

Write the record via the helper. Substitute `<skill_base_dir>` with the "Base
directory for this skill" absolute path from your runtime context header.
Substitute `<repo_root>` with the absolute repo root (parent of
`adversarial-plan-review/`), derived from `<skill_base_dir>` by stripping three
trailing path components. Substitute `<mode>` with the run's `mode` from
`run.json` — `apply` on the `revised`/`no-findings` routes (the dry-run route
overrides it to `dry-run`). Never substitute a relative path — `sys.path.insert`
resolves relative to CWD, which may not be the repo root:

```bash
python3 -c "
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path('<skill_base_dir>').parent.parent / 'scripts'))
from run_metrics import build_record, write_record
detail = json.loads(sys.stdin.read())
rec = build_record(
    run_id='<run_id>',
    plugin='adversarial-plan-review',
    mode='<mode>',
    outcome='<outcome>',
    detail=detail,
)
print(write_record(rec, root='<repo_root>'))
" <<'JSON'
<detail JSON object>
JSON
```

Best-effort: if the command exits non-zero, warn —
`"Warning: failed to write run-metrics log; continuing."` — and do not fail the
run.

### Emit routing

- **Empty findings guard** (in Phase 3, "Empty findings guard"): after printing
  `No findings this run. Plan looks good.`, emit with `outcome = "no-findings"`,
  `verdicts = null`, `issue_counts.total = 0` (all severities 0),
  `verdict_detail = []`, `unsupported_rejections = 0`, then stop.
- **`--dry-run` exit point**: after printing the dry-run message, emit with
  `outcome = "dry-run"`, `mode = "dry-run"`, `verdicts = null`, `issue_counts`
  from the curated ledger, `verdict_detail = []`, `unsupported_rejections = 0`,
  then stop.
- **Step 6 gate** (in Step 6, "If gated: `decompose-required` terminal state"): after printing the
  `## Change-Size Gate — decompose-required` block, emit with `outcome = "decompose-required"`,
  `verdicts = null`, `issue_counts.total = 0` (all severities 0), `agent_dispatches = 1`, `verdict_detail = []`, `unsupported_rejections = 0`, then stop.
- **Step 6 skip** (in Step 6, "If skipped: `skipped-small` terminal state"): after printing the
  `Plan review skipped:` line, emit with `outcome = "skipped-small"`, `verdicts = null`,
  `issue_counts.total = 0` (all severities 0), `agent_dispatches = 1`, `verdict_detail = []`, `unsupported_rejections = 0`, then stop.
- **Phase 4 completion**: after printing the `## Plan Revision Summary`, emit
  with `outcome = "revised"`, `verdicts` from the verdict counts,
  `verdict_detail` and `unsupported_rejections` from the evidence check (`[]` /
  `null` if it failed), then stop.
- **Working-tree integrity violation** (any of the five guard sites): after
  printing the `Error: working-tree integrity violation...` block, emit with
  `outcome = "integrity-violation"`, `verdicts = null`, `issue_counts.total = 0`
  (all severities `0`), `verdict_detail = []`, `unsupported_rejections = 0`,
  `detail.violated_agent` and `detail.integrity_reasons`
  set per "## Working-tree integrity guard" above, then stop.
