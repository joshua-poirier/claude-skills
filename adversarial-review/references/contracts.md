# Contracts Reference

> For full JSON schemas, see `references/output-schema.md`. For domain categories, see `references/reviewer-domains.md`.

This page summarises the responsibility, constraints, and interface of every agent and skill in the adversarial-review system. Each entry lists what the component **must do**, what it **must NOT do**, and its expected input at a glance.

---

## reviewer-generalist

**Owner:** Agent — `agents/reviewer-generalist.md`
**Scope:** Correctness, maintainability, and obvious performance smells on the diff.

### Must do
- Inspect every changed file in the diff.
- Report bugs, regressions, and unhandled edge cases.
- Report dead code, poor naming, and readability issues.
- Report O(n²) loops and repeated I/O calls.
- Return one JSON payload per round (§1 of `output-schema.md`).
- When provided prior issues to revisit, emit exactly one `prior_issue_actions` entry per prior issue.
- When the diff adds or modifies a headline acceptance/integration test, verify its CI gate is reachable (some CI job sets the gating env var) and that it positively asserts the acceptance behaviour; flag dormant or assertion-free headline tests.

### Must NOT do
- Assign `id`, `canonical_key`, or `snippet_fingerprint` (controller-owned fields).
- Decide convergence or issue verdicts.
- Edit files.

### Input (at a glance)
```
{
  diff,
  implementer_changes_this_round?,   // present from round 2 onward when the prior implementer made changes
  prior_curated_issues_from_self?,   // present from round 2 onward
  round
}
```

---

## reviewer-security

**Owner:** Agent — `agents/reviewer-security.md`
**Scope:** Security — auth/authz, injection, secrets, crypto, deserialization, request boundaries.

### Must do
- Inspect the full diff for security issues.
- Treat `security_path_globs[]` as priority hints, not as a scope restriction.
- Return one JSON payload per round.
- Emit one `prior_issue_actions` entry per provided prior issue.

### Must NOT do
- Report architecture or maintainability issues.
- Assign `id`, `canonical_key`, or `snippet_fingerprint`.
- Edit files.

### Input (at a glance)
```
{
  diff,
  implementer_changes_this_round?,
  prior_curated_issues_from_self?,
  round,
  security_path_globs[]
}
```

---

## reviewer-architecture

**Owner:** Agent — `agents/reviewer-architecture.md`
**Scope:** Diff compliance with repository architecture docs. The controller pre-filters the diff to scope-map files before dispatch (normal path); when no diff files match the scope map, the full unfiltered diff is passed instead (fallback path).

### Must do
- Review only files present in the received diff (pre-filtered to scope-map files on the normal path; full unfiltered diff on the fallback path).
- Use loaded architecture docs as the authoritative standard.
- Return one JSON payload per round.
- Emit one `prior_issue_actions` entry per provided prior issue.

### Must NOT do
- Reference or raise findings about files not present in the received `diff.files[]`.
- Invent architectural constraints not present in the loaded docs.
- Assign `id`, `canonical_key`, or `snippet_fingerprint`.
- Edit files.

### Input (at a glance)
```
{
  diff,                             // pre-filtered to scope-map files (normal path)
                                    // or full unfiltered diff (fallback path)
  implementer_changes_this_round?,  // scope-map-filtered; omitted when none survive filtering
  notes?,                           // present only on fallback path
  architecture_docs[],              // entries may carry content_integrity: "suspect"
  prior_curated_issues_from_self?,
  round
}
```

**Skipped when:** no architecture docs are found, or docs are found but the scope map is empty.

**Fallback path:** When the scope map is non-empty but no diff files match it, the controller passes the full unfiltered diff with a `notes` caveat instead of skipping the reviewer.

---

## reviewer-iac

**Owner:** Agent — `agents/reviewer-iac.md`
**Scope:** IaC-specific issues — lifecycle protection, backend drift, IAM hygiene, resource policies, provider pinning, sensitive outputs, OIDC trust, IAM action completeness.

### Must do
- Inspect IaC files in the diff (`.tf`, `.tfvars`, `.tf.json`, `pulumi.yaml`, `Pulumi.yaml`, `Pulumi.<stack>.yaml`, CloudFormation templates).
- Report missing lifecycle protections, backend drift, IAM hygiene violations, missing resource policies, unpinned dependencies, sensitive output exposure, OIDC trust misconfigurations, and incomplete IAM action pairs.
- Return one JSON payload per round (§1 of `output-schema.md`).
- When provided prior issues to revisit, emit exactly one `prior_issue_actions` entry per prior issue.

### Must NOT do
- Report findings from non-IaC files.
- Report general security, correctness, maintainability, or architecture findings.
- Assign `id`, `canonical_key`, or `snippet_fingerprint` (controller-owned fields).
- Edit files.

### Input (at a glance)
```
{
  diff,
  prior_curated_issues_from_self?,   // present from round 2 onward
  round,
  review_mode?                       // "prompt-content" when iac_prompt_modified is true
}
```

**Skipped when:** `iac_detected` is `false` AND `iac_prompt_modified` is `false` in the context-builder output (no IaC files in the diff and `agents/reviewer-iac.md` unchanged).

---

## meta-critic

**Owner:** Agent — `agents/meta-critic.md`
**Scope:** Deduplication, severity normalisation, conflict resolution, and curated output assembly.

### Must do
- Merge overlapping findings into single entries with combined provenance.
- Normalise severity across all reviewer outputs.
- Remove low-signal findings that do not meet the quality bar.
- Resolve conflicts between reviewer findings.
- Assign `root_cause_category` from the taxonomy in `reviewer-domains.md`.
- Produce a `round_summary` block.
- Return JSON conforming to §2 of `output-schema.md`.

### Must NOT do
- Merge issues that require materially different fixes.
- Assign `id`, `canonical_key`, or `snippet_fingerprint`.
- Decide convergence or issue verdicts.
- Edit files.
- Publish comments.

### Input (at a glance)
```
{
  round,
  diff,
  reviewer_outputs[],
  skipped_reviewers[]
}
```

---

## context-builder (skill)

**Owner:** Skill — `skills/context-builder/SKILL.md`
**Runs:** Once per round, on the main thread, before reviewer dispatch.

### Must do
- Run `git diff <base_ref>` and parse the result into a normalised diff payload.
- Enforce `limits.max_changed_files` and `limits.max_diff_lines`.
- Load architecture docs and resolve the scope map.
- Load or derive the security path globs list.
- Detect IaC files in the diff and return `iac_detected: bool` in the output payload.
- Detect modification of `adversarial-review/agents/reviewer-iac.md` and return `iac_prompt_modified: bool` in the output payload.
- Verify and repair architecture-doc content against the working tree (Step 6a); flag unrepairable docs `content_integrity: suspect`.

### Must NOT do
- Compute `snippet_fingerprint` or `canonical_key`.
- Load the issue ledger.

### Input (at a glance)
```
{
  base_ref,
  limits: { max_changed_files, max_diff_lines }
}
```

**Note:** context-builder also reads `architecture.docs`, `architecture.path_globs`, and `security.path_globs` from `.adversarial-review.yaml` (or uses defaults), then discovers and loads the files itself — they are not passed in as inputs.

### Output: diff_payload structure

The context-builder returns a `diff_payload` object with the following structure:

```json
{
  "base_ref": "origin/main",
  "round": 1,
  "files": [
    {
      "path": "string — repo-relative path (canonical identifier)",
      "side": "new | old",
      "hunks": [
        {
          "start_line": 10,
          "end_line": 14,
          "content": [...]
        }
      ],
      "renamed_from": null
    }
  ],
  "acceptance_criteria": [
    "string — deliverable from linked GitHub issue"
  ]
}
```

Note: The `acceptance_criteria` field is optional and omitted when no linked issue is found.

#### acceptance_criteria (optional)

- **Type**: `list[str]` or omitted
- **Source**: Extracted from linked GitHub issue by context-builder if:
  - A commit message contains `Closes|Fixes|Refs #<number>`
  - `gh` CLI is available and authenticated
  - The issue body contains `- [ ]` checklist items
- **Usage**: Passed through to reviewer agents to verify all stated deliverables appear in the diff
- **When omitted**: If no linked issue is found or extraction fails (silently skipped — not a failure)

#### pr_context (optional, top-level)

- **Type**: object `{ number, title, body }` or omitted
- **Placement**: a **top-level** field of the context-builder output (sibling of
  `diff_payload` and `changelog_inconsistencies`) — NOT nested inside
  `diff_payload`.
- **Source**: `gh pr view --json number,title,body,state` for the current branch (only included when `state == "OPEN"`; `state` is dropped from the stored object).
- **Usage**: Passed by the controller to the **generalist reviewer only**, which
  cross-checks factual claims in `body` against the diff and flags
  contradictions as ordinary correctness findings anchored to a diff file.
- **When omitted**: No open PR for the branch, or `gh` unavailable/unauthenticated
  (silently skipped — not a failure). Phase D dispatches do not re-run
  context-builder, so `pr_context` is unavailable there.

#### architecture_docs[].content_integrity (optional, per-entry)

- **Type**: string — one of `"repaired"` | `"suspect"` — or omitted.
- **Source**: `verify_architecture_docs` (context-builder Step 6a).
  - Omitted: doc verified clean (content matched working-tree file after normalisation).
  - `"repaired"`: content diverged from disk and was overwritten with the authoritative on-disk text. Content is trustworthy; the field is a durable audit signal only.
  - `"suspect"`: doc could not be re-read to verify/repair (absent, unreadable, or path-traversal). Content is unreliable.
- **Consumed by**: the **architecture reviewer only**, which refuses to ground a finding solely in a suspect doc. Repaired docs are treated identically to clean docs.

---

## review-loop-controller (skill)

**Owner:** Skill — `skills/review-loop-controller/SKILL.md`
**Runs:** Main thread; owns the ledger and all round transitions.

**Phases:**
- **Phase A** — Determine eligible reviewers for the round.
- **Phase B** — Receive reviewer and meta-critic outputs; compute fingerprints and canonical keys; assign stable IDs; reconcile the ledger; recompute convergence.
- **Phase C** — Read verdicts from implement-review; apply verdict-driven transitions; recompute reviewer eligibility and convergence.
- **Phase D** — Dispatch every reviewer whose scope was touched by the implementer this round on the implementer diff (parallel fan-out; generalist + any of security/architecture/iac/iac_ci whose scope matches), curate via the meta-critic, and integrate any new findings into the ledger as open issues — all before convergence is evaluated. See `skills/review-loop-controller/SKILL.md` Phase D D3 for the dispatch-set rule.

### Must do
- Own the convergence decision exclusively.
- Enforce the round cap.
- Control the publish attempt (gating all comment publication).
- Compute `snippet_fingerprint` and `canonical_key` for every curated issue.
- Assign stable, monotonic `id` values to curated issues.
- Resolve model per reviewer and round using `resolve_model(reviewer, round)` from `models` config (or built-in defaults) and pass it to each Agent dispatch.
- After each apply-mode implementer phase, persist the parsed implementer micro-diff to `.adversarial-review/implementer-micro-diff-round-N.json` when non-empty, and pass it to next-round reviewers (generalist, security, architecture — scope-filtered for the latter) as the `implementer_changes_this_round` field.

### Must NOT do
- Delegate convergence decisions to any agent or other skill.
- Bypass verdict-driven transitions when progressing rounds.

### Input (at a glance)
```
{
  run_config,        // from run.json written by adversarial-review entry point
  context_payload,   // from context-builder
  round              // managed internally across phases
}
```

---

## implement-review (skill)

**Owner:** Skill — `skills/implement-review/SKILL.md`
**Runs:** Main thread; edits files; runs after Phase B each round unless `--dry-run` is set.

### Must do
- Choose a verdict (`accepted`, `modified`, `rejected`, `deferred`) for every open curated issue.
- Apply file edits for issues with `accepted` or `modified` verdicts.
- Write all verdicts to `.adversarial-review/verdicts-round-N.json`.
- When two issues conflict: apply one and record the other as `rejected` or `deferred` with a justification that names the conflicting issue ID.

### Must NOT do
- Modify the curated ledger directly.
- Skip any open curated issue.
- Filter issues by `min_severity` (all open issues must receive a verdict).
- Publish comments.

### Input (at a glance)
```
{
  round,
  open_curated_issues[],   // from review-loop-controller Phase B
  dry_run
}
```

---

## adversarial-review entry point (skill)

**Owner:** Skill — `skills/adversarial-review/SKILL.md`
**Runs:** Main thread; user-facing entry point; thin shim only.

### Must do
- Parse per-run CLI overrides: `--base`, `--no-comment`, `--max-rounds`, `--reviewers`, `--dry-run`.
- Wipe and initialise the `.adversarial-review/` working directory.
- Write `run.json` with the resolved run configuration.
- Add `.adversarial-review/` to `.gitignore` if not already present.
- Hand off execution to the `review-loop-controller` skill.

### Must NOT do
- Perform reviewer dispatch.
- Perform issue curation or meta-critic work.
- Perform file editing (implementer work).

### Input (at a glance)
```
CLI flags: [--base <ref>] [--no-comment] [--max-rounds <n>]
           [--reviewers <list>] [--dry-run]
```
