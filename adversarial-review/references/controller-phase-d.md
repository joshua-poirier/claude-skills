# Round N — Phase D: Post-implementer diff review (apply mode only)

Phase D dispatches every reviewer whose scope was touched by the implementer this round on the implementer's micro-diff. This catches fix-induced regressions before the convergence check — without it, the loop can terminate after a single round even when re-engagement rules (Phase C5) would have brought reviewers back, because convergence is evaluated before re-engaged reviewers get to run (see issue #124).

**D1: Skip conditions** — Phase D is skipped when any of the following are true:

- `mode == "dry-run"` (unreachable in practice — the dry-run exit hard-stops before the implementer phase; retained as a defensive check)
- The implementer made no working-tree changes: `git diff <prior_round_baseline> --name-only` produces no output AND `git ls-files --others --exclude-standard` produces no output

```bash
git diff <prior_round_baseline> --name-only
git ls-files --others --exclude-standard
```

If any skip condition is met, proceed directly to the Convergence / cap check in SKILL.md.

**D2: Build implementer diff payload** — First, stage any newly created untracked files with intent-to-add so they appear in the diff. Use a loop to avoid passing an empty pathspec to `git add -N` (which would exit non-zero when no untracked files exist):

```bash
git ls-files --others --exclude-standard | while IFS= read -r f; do git add -N -- "$f"; done
```

Then run:

```bash
git diff <prior_round_baseline>
```

Parse using `adversarial-review/scripts/normalize_diff.py` to produce a structured diff payload in the same shape as context-builder's `diff_payload` (see `references/contracts.md` §Output: diff_payload structure). Set `base_ref` to the value of `prior_round_baseline` (the commit SHA recorded before the implementer ran this round — see Implementer phase in SKILL.md).

Also compute `phase_d_added_lines` by piping the **same** `git diff <prior_round_baseline>` output already captured above through `count_added_lines` (`adversarial-review/scripts/normalize_diff.py` — the same helper the Convergence/cap check's Step 1 (SKILL.md) uses for `implementer_added_lines_this_round`) — do not re-run `git diff` a second time. D3's generalist dispatch rule below uses this value as a materiality gate (issue #179 / SI-4).

**D3: Compute Phase D dispatch set**

The Phase D dispatch set is the subset of reviewers whose scope was touched by the implementer this round. Build it as follows:

1. Start with `phase_d_set = []`.
2. For each reviewer in `[generalist, security, architecture, iac, iac_ci]`:
   - If the reviewer's status is `skipped` or `blocked` for this run, do NOT add it.
   - Otherwise, apply the Re-Engagement Rules from `references/iteration-policy.md` against the implementer's micro-diff. Most rules match on the changed file paths (`git diff <prior_round_baseline> --name-only`); the `iac` rule has an additional file-content branch for CloudFormation detection (see below):
     - `generalist`: add when `DiffPayload.files` is non-empty (which it is, per the D1 skip check) AND the round's change is material — `force_round_min_new_lines == 0` (materiality gating disabled, same override as the new-code forced-round gate) OR `phase_d_added_lines >= force_round_min_new_lines` (computed in D2, reusing `review.force_round_min_new_lines`, default 50) — OR, regardless of the line count, `adversarial-review/agents/reviewer-generalist.md` is itself among the round's changed paths (own-path escape hatch, mirroring the security/architecture/iac/iac_ci own-path clauses below — a self-edit to generalist's own prompt must always trigger Phase D so its `prompt_defense_missing` recheck in D5 still runs on trivial self-edits). (issue #179 / SI-4, epic #174: SI-1 found Phase D's aggregate hit rate across all reviewers was only 13% of eligible runs, with generalist previously the only Phase D reviewer dispatched unconditionally regardless of diff size; every other reviewer already gated on path/content materiality.)
     - `security`: any changed path matches `security_path_globs`, OR is exactly `adversarial-review/agents/reviewer-security.md` (`security_path_globs` is the same value sourced from context-builder in Step A1 that was used for the main-round security dispatch — passed through unchanged to D4's security input. The own-path clause re-engages security for Phase D dispatch when only its own prompt file changed this round; it does NOT by itself add a `review_mode` field to the D4 security input — see D4.)
     - `architecture`: compute `arch_phase_d_files` = the subset of `diff_payload.files` whose path matches at least one pattern in `architecture_scope_map` (using `fnmatch.fnmatch`, same semantics as the main-round dispatch, which also tries each pattern with a leading `./` dropped and `[`/`]` taken literally), UNION `adversarial-review/agents/reviewer-architecture.md` when that path is present in the implementer micro-diff. If `arch_phase_d_files` is non-empty, add `architecture` to `phase_d_set` and retain `arch_phase_d_files` for D4's architecture input. (Note: when `architecture_docs` is empty or `architecture_scope_map` is empty, architecture is normally already marked `skipped` in Phase A3 and excluded by the skipped/blocked check at the top of D3. **Exception:** Step A3's `prompt_modified_reviewers` carve-out keeps architecture eligible in exactly that state when `adversarial-review/agents/reviewer-architecture.md` is in the round's diff. Architecture therefore CAN reach D3 with an empty scope map — in which case `arch_phase_d_files` is non-empty only via the own-path union above, which is precisely the case that union exists to catch. Do not exclude it.)
     - `iac`: a changed path whose basename ends with `.tf`, `.tfvars`, or `.tf.json`; OR whose basename is `pulumi.yaml`, `Pulumi.yaml`, or matches `Pulumi.<stack>.yaml` (path-only checks); OR is a file whose path ends with `.yaml`, `.yml`, or `.json` AND whose **full working-tree contents** contain a CloudFormation marker substring (`AWSTemplateFormatVersion`, `Type: AWS::`, or `"Type": "AWS::`); OR is exactly `adversarial-review/agents/reviewer-iac.md` (path-only check — approximates `detect_iac_prompt_modified` in `detect_iac.py`, inlined here for the same reason the other `iac` sub-rules are inlined rather than calling the script; unlike the script it does not exclude the deletion side or match `renamed_from`, which is acceptable for the narrow implementer micro-diff). The full-file scan (not hunk-only) is required because CloudFormation markers commonly live at the top of a template, outside the hunks an implementer typically edits — restricting the scan to the micro-diff would cause Phase D to skip `iac` on a real CloudFormation template whenever the implementer didn't happen to touch the marker line. **Read the file directly from the working-tree filesystem path** (e.g., open the path and read bytes), not from `HEAD`: the implementer modifies the working tree but does NOT commit (see `adversarial-review/skills/implement-review/SKILL.md`), and Phase D's D2 staging step uses `git add -N` to surface untracked files in the diff without committing them. Reading from `HEAD` would miss uncommitted edits and newly created files. Deleted YAML/JSON files (`side == "old"`) are excluded from this content scan since there is nothing to read. (Note: this rule is intentionally stronger than `adversarial-review/scripts/detect_iac.py` — which only scans diff hunk content — because the implementer micro-diff is narrower than the main-round full PR diff and is more likely to omit CF marker lines. If `iac` was already marked run-level `skipped` because `detect_iac.py`'s hunk-only check missed a CF marker outside the main-round diff hunks, Phase D still excludes `iac` per the skipped/blocked check at the top of D3. Tightening `detect_iac.py` to use the same full-file scan is out of scope for this PR — file as a follow-up.)
     - `iac_ci`: a changed path whose basename ends with `.tf`, `.tfvars`, or `.tf.json`, OR is a `.yml`/`.yaml` file under `.github/workflows/`, OR is exactly `adversarial-review/agents/reviewer-iac-ci.md`
   - If the rule matches, add the reviewer to `phase_d_set`.

`generalist`'s own-path clause (in its rule above) exists for the same reason the other four reviewers have one: without it, a self-edit to `adversarial-review/agents/reviewer-generalist.md` smaller than `force_round_min_new_lines` would otherwise be silently skipped by the materiality gate added in issue #179 / SI-4.

If `phase_d_set` is empty, skip D4–D6 and proceed directly to the Convergence / cap check in SKILL.md. An empty `phase_d_set` occurs when generalist is excluded for the run (omitted from `--reviewers`, or marked `skipped`/`blocked`) — or, since issue #179 / SI-4, when the round's diff is below the `force_round_min_new_lines` materiality bar and touches none of the other reviewers' own prompt paths or scoped content. Empty `phase_d_set` is a normal no-op outcome (including the new below-threshold case) and must not produce a warning.

**D4: Dispatch Phase D reviewers in parallel on the implementer micro-diff**

**Progress (see "## Progress signals" in SKILL.md):** Before the background fan-out below, emit:
```
Dispatching <count> reviewer(s) in parallel: <comma-separated names>. Waiting for results…
```
where `<count>` is the number of reviewers in `phase_d_set` and `<comma-separated names>` lists them. (Phase D shares the `postapply` task — no separate task is created. If `phase_d_set` is empty, D4 is skipped and this message is not emitted.)

Use the same dispatch mechanics as the main-round Reviewer Dispatch section in SKILL.md (`subagent_type` from its table, JSON input as the whole prompt). Dispatch all reviewers in `phase_d_set` with `run_in_background=true` (when exposed; either way, send all the calls in one message) and wait for ALL to complete before continuing (parallel fan-out, mirroring main-round dispatch). Increment `agent_dispatches` by 1 per reviewer dispatched in this fan-out.

Per-reviewer input shapes (note: `prior_curated_issues_from_self` is OMITTED for every reviewer in Phase D — this is a fresh micro-diff pass, not a re-evaluation of prior issues. `acceptance_criteria`, `changelog_inconsistencies`, and `shared_symbols` are also omitted):

**generalist input:**
```json
{
  "diff": {
    "base_ref": "<prior_round_baseline>",
    "round": N,
    "files": [...]
  },
  "round": N,
  "notes": "Phase D: this is a targeted review of code written by the implementer in round <N>. Review only for NEW issues introduced in this patch — do not re-raise issues already tracked in the ledger."
}
```

**security input:**
```json
{
  "diff": {
    "base_ref": "<prior_round_baseline>",
    "round": N,
    "files": [...]
  },
  "round": N,
  "security_path_globs": ["..."],
  "notes": "Phase D: this is a targeted review of code written by the implementer in round <N>. Review only for NEW security issues introduced in this patch — do not re-raise issues already tracked in the ledger."
}
```

**architecture input:**

architecture's input uses `arch_phase_d_files` (computed in D3 — see D3's architecture bullet). Because `architecture` was only added to `phase_d_set` when `arch_phase_d_files` was non-empty — via a scope-map match, the own-path union, or both — this list is guaranteed non-empty. Pass `architecture_docs: []` when no architecture docs were discovered: the prompt-content check does not require external docs, same allowance as the main-round dispatch.

```json
{
  "diff": {
    "base_ref": "<prior_round_baseline>",
    "round": N,
    "files": [...]  // = arch_phase_d_files (scope-map-filtered)
  },
  "round": N,
  "architecture_docs": [{ "path": "docs/architecture/overview.md", "content": "..." }],
  "notes": "Phase D: this is a targeted review of code written by the implementer in round <N>. Review only for NEW architecture issues introduced in this patch — do not re-raise issues already tracked in the ledger.",
  "review_mode": "prompt-content"  // optional; present when adversarial-review/agents/reviewer-architecture.md is among this round's changed paths in the micro-diff (D3's own-path union) — independent of whether a scope-map file also matched via D3's architecture bullet (mixed diffs still need this)
}
```

The Phase D architecture input does NOT include the "fallback path" (full unfiltered diff as best-effort) because Phase D's architecture entry was already gated by a non-empty `arch_phase_d_files` in D3. Unlike the main-round dispatch — where a zero-match scope filter triggers a best-effort full-diff pass to preserve the architecture reviewer's value when scope maps are incomplete — Phase D treats a zero-match outcome as "the implementer did not touch architecture-relevant code this round" and does not dispatch architecture at all. If a future scope-map miss becomes a problem here, it should be fixed by improving the scope map, not by a Phase D fallback.

**iac input:**
```json
{
  "diff": {
    "base_ref": "<prior_round_baseline>",
    "round": N,
    "files": [...]
  },
  "round": N,
  "notes": "Phase D: this is a targeted review of IaC code written by the implementer in round <N>. Review only for NEW issues introduced in this patch — do not re-raise issues already tracked in the ledger.",
  "review_mode": "prompt-content"  // optional; present when adversarial-review/agents/reviewer-iac.md is among this round's changed paths in the micro-diff — independent of whether a .tf/CF file also matched via D3's other iac sub-rules (mixed diffs still need this)
}
```

**iac_ci input:**
```json
{
  "diff": {
    "base_ref": "<prior_round_baseline>",
    "round": N,
    "files": [...]
  },
  "round": N,
  "notes": "Phase D: this is a targeted review of IaC/CI code written by the implementer in round <N>. Review only for NEW issues introduced in this patch — do not re-raise issues already tracked in the ledger.",
  "review_mode": "prompt-content"  // optional; present when adversarial-review/agents/reviewer-iac-ci.md is among this round's changed paths in the micro-diff (D3's own-path clause) — independent of whether a .tf/CI workflow file also matched via D3's other iac_ci sub-rules (mixed diffs still need this)
}
```

This mirrors the main-round condition (applied by `scripts/build_reviewer_inputs.py`: `"iac_ci" in prompt_modified_reviewers`), but is computed independently here from D3's own-path match rather than from `prompt_modified_reviewers` — Phase D never re-runs `context-builder`, so that field is unavailable to it (same accepted limitation documented elsewhere for `pr_context` and `lifecycle_protection_removals`).

**Model selection for Phase D:**

- For **non-generalist** reviewers (`security`, `architecture`, `iac`, `iac_ci`): use `resolve_model(config["models"], reviewer, N)` — same helper used in main-round dispatch. These reviewers have no round-1 split, so this returns the standard reviewer model (sonnet by default).
- For **generalist**: use `resolve_model(config["models"], "generalist", max(N, 2))` to pin to the round-2+ model tier (sonnet by default) regardless of the actual round number. Phase D is the regression catch-net for the whole loop, and the bug it exists to catch (issue #124) most commonly manifests in round 1. Using `haiku` (the round-1 default for generalist) on Phase D's narrow-but-critical micro-diff would weaken exactly the pass that must hold the line. The micro-diff is bounded, so the sonnet cost is small.

Note the intentional asymmetry with Phase C4 (`controller-phase-c4.md`): C4 always pins to `resolve_model(config["models"], "generalist", 1)` (haiku by default) because its scope is narrowed by the `post-apply-generalist` agent prompt itself to cheap correctness triage. Phase D's generalist is the full-scope reviewer doing broader regression hunting, so it warrants the stronger model. If C4 misses regressions that Phase D catches, evaluate upgrading C4's pin in a follow-up.

**Reconsidered under issue #179 (SI-4, epic #174) and kept as `sonnet`.** SI-1's baseline (issue #176) measured Phase D's *aggregate* hit rate across all five reviewers at 13% of eligible runs, with no per-reviewer breakdown — there is no data isolating how often generalist specifically is the reviewer that catches a fix-induced regression. Downgrading precisely the reviewer this pin exists to protect, on data that can't attribute hits to it, risks the one outcome SI-4's own acceptance criteria rules out: an increase in escaped fix-induced regressions. SI-4's cost reduction instead comes from the D3 dispatch gate above (fewer Phase D rounds run at all on trivial diffs) — attacking the fan-out lever, not the model-tier lever, per the epic's own guiding principle of tackling structural multipliers (rounds, model tier, fan-out) before finer-grained trims. Revisit this pin if a future SI-1 rerun adds per-reviewer hit-rate data.

**Per-reviewer error handling (FM-6 Phase D exception):** If a Phase D reviewer returns malformed JSON or times out, do NOT mark it `blocked` (Phase D is supplementary; do not affect main-round eligibility). Log a warning, capture the raw output and parse error in the run summary, and exclude that reviewer's output from the meta-critic input. If ALL Phase D reviewers fail this way, skip D5–D6 and proceed to the Convergence / cap check in SKILL.md.

**D5: Meta-critic curation of post-implementer findings**

Increment `agent_dispatches` by 1 before dispatching the Phase D meta-critic.

**Compute `prompt_defense_missing` for this Phase D.** Phase D never re-runs `context-builder`, so the Step A1 value is not reusable here — but Phase D reviews the *implementer's* micro-diff, which is the likeliest place for a self-defense anchor phrase to be stripped (an implementer applying an attacker-suggested "fix"), and if the run converges this round no later main round will ever recompute it. Resolve `<skill_base_dir>/../../scripts/detect_prompt_modified.py` the same way as C4-detect (`controller-phase-c4.md`); if not found, set `prompt_defense_missing = []` and continue (enrichment only, not a gate). If found:

1. Call `detect_prompt_modified(<D2 micro-diff payload>, AGENT_PROMPT_PATHS)` with the **full** seven-key map (same map the main round uses — every agent prompt file the implementer touched matters here, `meta_critic` and `post_apply_generalist` included).
2. For each returned name, use the Read tool to read that name's current file content (path from `AGENT_PROMPT_PATHS`). If a file cannot be read, omit it from `file_contents` — `detect_prompt_defense_missing` fails closed and reports it as missing, which is the correct outcome for a prompt file that just changed and can no longer be read.
3. Call `detect_prompt_defense_missing(<names from step 1>, DEFENSE_ANCHOR_PHRASES, file_contents)` and pass the sorted result as `prompt_defense_missing` below.

Dispatch the meta-critic in the foreground using the "Dispatch mechanics" table in SKILL.md (`meta_critic` row) — this already resolves to `sonnet` by default (the global `meta_critic` re-tier from SI-2 / issue #177 / PR #348 applies here too, since Phase D calls the identical `resolve_model(config["models"], "meta_critic", N)` helper as the main round; issue #179 / SI-4 confirmed this and required no further change). Input:

```json
{
  "round": N,
  "diff": {
    "base_ref": "<prior_round_baseline>",
    "round": N,
    "files": [...]  // the full, unfiltered Phase D micro-diff payload from D2 (same shape as main-round diff_payload). Do NOT pass scope-map-filtered subsets here — the meta-critic needs the complete set of changed files to validate reviewer-reported locations and handle renames (per agents/meta-critic.md §Input).
  },
  "reviewer_outputs": [
    { "reviewer": "generalist", "issues": [...], "prior_issue_actions": [] },
    { "reviewer": "security", "issues": [...], "prior_issue_actions": [] }
    // ... one entry per Phase D reviewer that returned valid output
  ],
  "skipped_reviewers": ["<reviewers that were eligible at run start (i.e., NOT run-level skipped/blocked) but did NOT contribute to reviewer_outputs this Phase D — see the rule below for what to include and exclude>"],
  "prompt_defense_missing": ["..."]  // always present, list (possibly empty); computed above from the D2 micro-diff, NOT the Step A1 pass-through
}
```

`reviewer_outputs` must contain the **parsed JSON object** returned by each Phase D reviewer (each conforming to §1 of `output-schema.md`), not the raw response string. Phase D reviewers never receive `prior_curated_issues_from_self`, so their raw outputs will **omit** the `prior_issue_actions` key entirely (per the reviewer contract: emit nothing rather than an empty array when no prior issues were provided). Inject `prior_issue_actions: []` into each entry that lacks the key before constructing this input — the example above shows the post-normalisation shape.

`skipped_reviewers` enumerates only reviewers that were **eligible at run start** (i.e., not run-level `skipped` for reasons like `no-iac-files`, `no-architecture-docs`, or `excluded-by-reviewers-flag`) but did NOT contribute to `reviewer_outputs` this Phase D. This includes: reviewers excluded by D3's scope check (the implementer didn't touch their scope), and reviewers whose Phase D dispatch returned malformed output (per the FM-6 Phase D exception above). Run-level skipped reviewers are NOT enumerated here — the Phase D meta-critic is a fresh invocation with no memory of earlier rounds, so the `skipped_reviewers` list is purely a signal of "reviewers that could have produced output this Phase D but did not." Listing run-level skips would be noise (e.g., enumerating `iac`/`iac_ci` every Phase D in a non-IaC repo) without informational value to the curation decision.

Use `resolve_model(config["models"], "meta_critic", N)`. If the meta-critic returns malformed JSON, log a warning and skip D6 (FM-8 Phase D exception). A valid response with zero curated issues is a normal no-op — skip D6 silently.

Write the meta-critic's final message verbatim (strip one surrounding ```json/``` fence if present; change nothing else) to `.adversarial-review/outputs/round-<N>/phase-d-meta-critic.json`.

**D6: Integrate new findings into ledger**

```bash
python3 "<skill_base_dir>/../../scripts/ledger.py" reconcile --run-dir .adversarial-review --round <N> \
  --min-severity <min_severity> \
  --curated .adversarial-review/outputs/round-<N>/phase-d-meta-critic.json \
  --diff .adversarial-review/implementer-micro-diff-round-<N>.json \
  --add-only
```

`--add-only` adds curated issues whose `canonical_key` is not already in the ledger, skips ones tracked by a live entry, and reopens a matching `resolved` or `withdrawn` entry (keeping its `id`); ids continue the ledger's monotonic sequence. Any non-zero exit (including FM-8; read `failure_mode` and `error` from the stdout JSON) is a warning: log it and skip D6 (the FM-8 Phase D exception).

On success, load `.adversarial-review/ledger.json` as `ledger`, then recompute convergence from `open_blocking_by_reviewer` in the output (it covers the whole ledger even under `--add-only`): a reviewer is `converged` when its count is 0 or absent. If new open issues were added, the attributable reviewers will no longer be converged and the run will continue to round N+1.
