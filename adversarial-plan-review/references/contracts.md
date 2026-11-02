# Contracts Reference

> For full JSON schemas, see `references/output-schema.md`. For domain categories, see `references/reviewer-domains.md`. For catalogued error conditions, see `references/failure-modes.md`.

This page summarises the responsibility, constraints, and interface of every agent and the controller skill in the adversarial-plan-review system. Each entry lists what the component **must do**, what it **must NOT do**, and its expected input at a glance. This is a single-round process — no agent here has a round-2+ codepath.

---

## adversarial-plan-review (controller skill)

**Owner:** Skill — `skills/adversarial-plan-review/SKILL.md`
**Runs:** Main thread; user-facing entry point; owns all four phases plus the Step 6 change-size gate.

### Must do
- Parse CLI arguments (`<plan-file>`, `--ticket`, `--dry-run`, `--reviewers`, `--allow-large`, `--skip-below`).
- Validate the plan file exists and is readable before doing anything else.
- Resolve models per agent (`resolve_model.py`) and record them in `run.json`.
- Wipe and initialise `.adversarial-plan-review/` and gitignore it.
- Run the Step 6 estimator + change-size gate before Phase 1.
- Bracket every agent dispatch with the working-tree integrity guard.
- Assign stable `APR-<run_id>-<seq>` IDs and compute `canonical_key`/`excerpt_fingerprint` for curated issues.
- Emit a durable run-metrics record at every terminal exit (`references/output-schema.md` §6).

### Must NOT do
- Perform reviewer, meta-critic, or plan-reviser work itself.
- Let the estimator's output pass through without validating it against §7 of `output-schema.md`. (SKILL.md only documents full schema-conformance validation at this one dispatch site — Phase 1/2/3 agent outputs are checked only for "no parseable JSON or errors," not full §1/§2 shape validation; see `references/failure-modes.md` items 6, 8, and 9.)
- Attempt automatic cleanup after a working-tree integrity violation.

### Input (at a glance)
```
CLI flags: <plan-file> [--ticket <N>] [--dry-run] [--reviewers <list>] [--allow-large] [--skip-below <loc>]
```

---

## estimator

**Owner:** Agent — `agents/estimator.md`
**Scope:** Change-size signal vector (LOC/files) for the Step 6 gate. Dispatched once per run, before Phase 1.

### Must do
- Read the plan and estimate diff lines per task.
- Cover every numbered task/step section (`tasks[]`).
- Return one JSON payload conforming to §7 of `output-schema.md`.
- Make `estimated_loc_total` equal the sum of `tasks[].estimated_loc`.

### Must NOT do
- Judge plan quality, feasibility, completeness, risk, or scope.
- Decide `gated`/`overridden` — that is the controller's job (`scripts/gate.py`).
- Edit files.

### Input (at a glance)
```
{ plan: { path, content } }
```

---

## reviewer-triage

**Owner:** Agent — `agents/reviewer-triage.md`
**Scope:** Fast Phase 1 structural scan — missing sections, contradictions, undefined terms, structural ambiguity. Runs before Phase 2, orientation-only.

### Must do
- Perform a broad structural scan and return one JSON payload conforming to §1 of `output-schema.md`.
- Use `high | medium | low` severity only.

### Must NOT do
- Report feasibility, alternatives, risk, or scope findings (those are Phase 2's job).
- Emit `prior_issue_actions` (triage is always a fresh single pass).
- Compute `id`, `canonical_key`, or `excerpt_fingerprint`.
- Edit files.

### Input (at a glance)
```
{ plan: { path, content, round: 1 }, round: 1 }
```

**Note:** Its output is transformed by the controller into `triage_findings` (`[{section, note}]`) and passed only to `completeness` and the meta-critic — never to the other four Phase 2 specialists, and never attributed in curated `sources[]`.

---

## reviewer-completeness

**Owner:** Agent — `agents/reviewer-completeness.md`
**Scope:** Missing edge cases, undefined behavior, unstated dependencies, absent rollback, missing acceptance criteria, missing observability.

### Must do
- Inspect the full plan and return one JSON payload conforming to §1 of `output-schema.md`.
- Cross-check `ticket_context` (when present) for acceptance-criteria gaps.
- Emit exactly one `prior_issue_actions` entry per entry in `prior_curated_issues_from_self` (when present).

### Must NOT do
- Report feasibility, scope, risk, or alternatives findings.
- Assign `id`, `excerpt_fingerprint`, or `canonical_key`.
- Emit `prior_issue_actions` as an empty array — omit the key entirely instead.
- Edit files.

### Input (at a glance)
```
{
  plan: { path, content, round: 1 },
  ticket_context?,       // omitted entirely when no --ticket
  triage_findings?,      // [{section, note}], optional
  prior_curated_issues_from_self?,
  round: 1
}
```

**Note:** The only Phase 2 specialist that receives `ticket_context` and `triage_findings`.

---

## reviewer-feasibility

**Owner:** Agent — `agents/reviewer-feasibility.md`
**Scope:** Invalid assumptions, technically unsound approaches, ignored constraints, unrealistic estimates, missing prerequisites.

### Must do
- Inspect every section and return one JSON payload conforming to §1 of `output-schema.md`.
- State concretely what breaks for every finding (name the function/API/property).
- Emit exactly one `prior_issue_actions` entry per prior issue (when present).

### Must NOT do
- Report completeness, scope, risk, or alternatives findings.
- Assign `id`, `canonical_key`, or `excerpt_fingerprint`.
- Edit files.

### Input (at a glance)
```
{ plan: { path, content, round: 1 }, prior_curated_issues_from_self?, round: 1 }
```

---

## reviewer-alternatives

**Owner:** Agent — `agents/reviewer-alternatives.md`
**Scope:** Better approaches not considered, unjustified trade-offs, reuse opportunities, missing standard patterns — only when materially better along a concrete dimension.

### Must do
- Return one JSON payload conforming to §1 of `output-schema.md`.
- Prefer one or two strong findings over an exhaustive marginal list.
- Emit exactly one `prior_issue_actions` entry per prior issue (when present).

### Must NOT do
- Report completeness, feasibility, scope, or risk findings.
- Ever use `critical` severity.
- Flag alternatives that are only marginally better or require similar effort.
- Edit files.

### Input (at a glance)
```
{ plan: { path, content }, prior_curated_issues_from_self?, round: 1 }
```

**Note:** No `plan.round` field (unlike `feasibility`/`completeness`) — see `output-schema.md` for the exact per-reviewer payload shape differences the controller constructs.

---

## reviewer-scope

**Owner:** Agent — `agents/reviewer-scope.md`
**Scope:** YAGNI violations, scope creep, over-engineering, premature generalisation.

### Must do
- Reference `plan.goal` explicitly in every `explanation`.
- Return one JSON payload conforming to §1 of `output-schema.md`.
- Emit exactly one `prior_issue_actions` entry per prior issue (when present).

### Must NOT do
- Report completeness, feasibility, alternatives, or risk findings.
- Ever use `critical` severity (scope tops out at `high`).
- Edit files.

### Input (at a glance)
```
{ plan: { path, content, goal }, prior_curated_issues_from_self?, round: 1 }
```

**Note:** Requires `plan.goal` (extracted by the controller from the plan's `**Goal:**` header) instead of `plan.round`. Controller behavior when the plan has no `**Goal:**` header at all is undefined — see `references/failure-modes.md` item 14.

---

## reviewer-risk

**Owner:** Agent — `agents/reviewer-risk.md`
**Scope:** Implementation, production, security, dependency, and performance risk.

### Must do
- Write every `explanation` as a concrete "if X happens, then Y occurs" scenario.
- Write every `suggestion` as a concrete, named mitigation.
- Return one JSON payload conforming to §1 of `output-schema.md`.
- Emit exactly one `prior_issue_actions` entry per prior issue (when present).

### Must NOT do
- Report completeness, feasibility, scope, or alternatives findings.
- Perform acceptance-criteria verification (that is `completeness`'s job).
- Emit `root_cause_category` — that field belongs to the meta-critic only.
- Assign `id`, `canonical_key`, or `excerpt_fingerprint`.
- Edit files.

### Input (at a glance)
```
{ plan: { path, content, round: 1 }, prior_curated_issues_from_self? }
```

**Note:** Omits the top-level `round` field present in most other reviewer payloads (provisional shape — see `agents/reviewer-risk.md`).

---

## meta-critic

**Owner:** Agent — `agents/meta-critic.md`
**Scope:** Deduplication, severity normalisation, conflict resolution, `root_cause_category` assignment, curated output assembly. Dispatched once per run after all Phase 2 reviewers return.

### Must do
- Merge overlapping findings into single entries with combined `sources[]` provenance.
- Normalise severity to the highest reported when reviewers disagree.
- Assign `root_cause_category` exclusively from `references/reviewer-domains.md`.
- Validate every `location.section` against the plan's actual heading hierarchy; reformulate or cleanly discard on a location error, and always record the decision in `conflicts_resolved[]`.
- Return one JSON payload conforming to §2 of `output-schema.md`.

### Must NOT do
- Merge issues that require materially different fixes, even if they share a location.
- Assign `id`, `canonical_key`, or `excerpt_fingerprint` (controller-owned).
- Decide convergence, assign verdicts, or edit files.
- Attribute `triage_findings` in `curated_issues[].sources[]` (triage is orientation-only and is not a `sources[].reviewer` enum value).

### Input (at a glance)
```
{
  round: 1,
  plan: { path, content },
  triage_findings?,        // orientation context only
  reviewer_outputs: [ { reviewer, issues, prior_issue_actions? } ],
  skipped_reviewers: []
}
```

---

## plan-reviser

**Owner:** Agent — `agents/plan-reviser.md`
**Scope:** Evaluates every curated finding and applies accepted/modified changes to the plan file. Dispatched once per run, after meta-critic, only when `curated_issues` is non-empty and `--dry-run` was not passed.

### Must do
- Emit exactly one verdict (`accepted | modified | rejected | deferred`) per entry in `findings[]` — no silent omissions.
- In `apply` mode: `Read(plan.path)` before the first `Edit`, then make surgical edits only.
- Re-read the file after each edit before deriving `old_string` for a later edit to the same section.
- Copy `issue_id`, `root_cause_category`, and `title` verbatim from the curated issue.
- Write the full §3 output object to `.adversarial-plan-review/verdicts-round-1.json`.
- Push back on incorrect or counterproductive findings — this is not a rubber stamp.

### Must NOT do
- Emit both `implementer_notes` and `revised_content` for the same verdict.
- Reject a finding solely because applying it is inconvenient.
- Mint new issue IDs or decide convergence.

### Input (at a glance)
```
{
  plan: { path, content, round: 1 },
  ticket_context?,       // { title, body }; omitted entirely when no --ticket
  findings: [ { id, root_cause_category, severity, title, explanation, suggestion, location } ],
  run: { run_id, mode, current_round: 1 }
}
```
