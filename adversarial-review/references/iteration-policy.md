# Iteration Policy

The `review-loop-controller` skill enforces the rules defined in this file.

---

## Convergence

A **reviewer** is `converged` when no `open` curated issue at or above `review.min_severity` remains attributable to it.

The **run** is `converged` when every reviewer is `converged`, `skipped`, or `blocked`, AND no `open` issue at or above `review.min_severity` remains.

Issues below `min_severity` are reported in the terminal summary but do not keep a reviewer active or block convergence.

A `blocked` reviewer is excluded from the eligible set for the rest of the run. Its absence does not prevent convergence, but the terminal summary MUST list every blocked reviewer by name.

**Primary reviewers.** `generalist` and `security` are the **primary** reviewers — they run on essentially every diff (unlike `architecture`/`iac`/`iac_ci`, which are conditionally `skipped` based on repository content). A primary reviewer that ends the run `blocked` is a silently-dropped core dimension, not a deliberate exclusion. When a primary reviewer that was **eligible this run** (final status is not `skipped`) ends `blocked` — i.e. the FM-6 repair retry did not recover it — the run does NOT converge clean. Its outcome is `incomplete` (see §Run Outcomes), and the terminal summary surfaces the lost dimension in a headline `Coverage loss:` line. A blocked *non-primary* reviewer whose scope did **not** genuinely match keeps the existing `converged-with-blocked-reviewers` behaviour (see the next paragraph). This is a terminal-classification rule only: the loop still terminates normally (a `blocked` reviewer stays excluded for the rest of the run — the repair retry is the single recovery attempt, so the loop never spins waiting on a reviewer that deterministically fails).

**Scope-matched non-primary reviewers → `degraded`.** A *non-primary* reviewer (`architecture`/`iac`/`iac_ci`) that was **eligible this run** (final status not `skipped`) and whose scope **genuinely matched** the diff but ends `blocked` is a dropped *triggered* dimension — the diff contained content that dimension exists to review, yet it produced no parseable output. The run does NOT converge clean; its outcome is `degraded` (see §Run Outcomes), and the `Coverage loss:` headline surfaces it. "Genuinely matched" is defined per reviewer: `iac_ci` eligibility *is* the content match (it is `skipped` with reason `no-iac-ci-files` when not detected, so a non-skipped one was detected); `iac` eligibility is the content match OR `iac_prompt_modified` (it is `skipped` with reason `no-iac-files` only when neither holds, so a non-skipped one had Terraform/Pulumi/CloudFormation content detected or reviewer-iac.md's own prompt modified); `architecture` requires `scope_genuinely_matched == true` — its main-round scope-map filter matched ≥1 diff file on the dispatch that produced the blocking output, NOT the best-effort full-diff fallback (architecture dispatched only via the fallback path did not actually match its scope and keeps `converged-with-blocked-reviewers`). Run-level `skipped` reviewers are excluded — they are legitimately absent and still count toward convergence. Like the primary→`incomplete` rule, this is terminal-classification only and keys on final status `blocked` (any reason, including FM-7); it does not change loop control flow. When a primary reviewer is also blocked, `incomplete` takes precedence over `degraded`.

**Verification gate precondition (apply mode; ticket #234).** When the run would otherwise converge, the controller runs the repo's detected test/lint suite via `run_verification` before declaring convergence. Convergence additionally requires that this run produced **no `failed` command**: a `failed` (ran-to-completion, non-zero) command is curated as an `open` `high` finding (`tooling-verification-failure`) through the standard meta-critic + ledger-integration path, which un-converges the run and re-engages the implementer. An `inconclusive` result (missing binary/venv, timeout, or toolchain version mismatch) or no detected commands does **not** block — it is reported inline (no silent skip) so the loop can always terminate. To prevent an unfixable command from consuming every remaining round, a consecutive-block count of ≥ 2 for the same command triggers an early `cap-hit` STOP. A timed-out `test` command runs targeted tests for the changed files: a targeted failure blocks, a targeted pass stays `inconclusive` (`scope: targeted`). The gate is skipped in dry-run mode.

---

## Round Cap

Default: `max_rounds: 3` (overridable in config or via `--max-rounds`).

A round is one full cycle of reviewer fan-out + meta-critic curation + optional implementer handling.

If the cap is reached with open issues at or above `min_severity`, the run terminates as **cap-hit** and reports the open issue IDs. A run that stops while the last verification-gate result is a failure is also **cap-hit** (see Run Outcomes).

---

## Re-Engagement Rules

A converged reviewer re-engages only when the implementer touched files in that reviewer's scope:

| Reviewer | Re-engages when implementer touched... |
|----------|----------------------------------------|
| generalist | any changed file |
| security | files matching configured or default security path globs, OR exactly `adversarial-review/agents/reviewer-security.md` |
| architecture | files matching the architecture scope map, OR exactly `adversarial-review/agents/reviewer-architecture.md` |
| iac | any file whose path ends with `.tf`, `.tfvars`, or `.tf.json`; any file whose basename is `pulumi.yaml`, `Pulumi.yaml`, or matches `Pulumi.<stack>.yaml`; or any `.yaml`/`.yml`/`.json` file whose **full working-tree contents** contain a CloudFormation marker (`AWSTemplateFormatVersion`, `Type: AWS::`, or `"Type": "AWS::`); or exactly `adversarial-review/agents/reviewer-iac.md`. The marker check is file-level, not diff-content-level — markers commonly live outside edited hunks, so dispatchers must scan the full file. |
| iac_ci | any file whose path ends with `.tf`, `.tfvars`, or `.tf.json`, OR any `.yml`/`.yaml` file under `.github/workflows/`, OR exactly `adversarial-review/agents/reviewer-iac-ci.md` |

> **Known dependency (follow-up):** the re-engagement rule above is file-level, but the run-level eligibility signals come from `adversarial-review/scripts/detect_iac.py` and `detect_iac_ci.py`, which currently scan only diff hunk content. A CF template whose markers fall outside the PR's main-round hunks will be missed at run start (`iac` marked `skipped`) and therefore won't participate in Phase C5 / Phase D regardless of what the implementer touches. Tightening the detection scripts to use a full-file scan is out of scope for issue #124 — file as a follow-up so re-engagement and detection agree at the file level.

When a reviewer re-runs, the controller provides its attributable curated issues so it can confirm, supersede, or withdraw them.

A non-converged reviewer always runs next round regardless of which files changed.

---

## Ledger Reconciliation — Stage 1 (Phase B, before implementer)

Executed in this order:

1. **Exact carry-forward:** curated issue exact-matches prior issue by `canonical_key` → carry forward `id`, preserve provenance, set `status=open`, update `last_seen_round`.

2. **Reviewer-directed continuity:** process `prior_issue_actions[]` from each re-running reviewer:
   - `still_applies` → keep issue alive under same `id`; if reviewer also emitted a new raw finding, carry `id` even when `canonical_key` changed.
   - `superseded` → same as `still_applies`; continuity transfers to curated issue built from `replacement_source_issue_id`.
   - `withdrawn` → remove that reviewer as active source for the prior issue.

   When attributable reviewers disagree: `still_applies`/`superseded` from any one reviewer keeps the issue alive.

3. **Reviewer-driven closure:**
   - All attributable rerunning reviewers withdrew + no replacement → `status=withdrawn`.
   - Prior `accepted` or `modified` issue; attributable reviewers re-ran and did not re-affirm → `status=resolved` (implementer fixed it).
   - Prior `rejected` or `deferred` → NOT resolved by reviewer silence; stays as-is unless explicitly withdrawn.

Exact-match canonical_key wins when both paths apply to the same new issue.

---

## Ledger Reconciliation — Stage 2 (Phase C, after implementer)

4. **Verdict-driven:** implementer recorded verdict for an `open` issue → set `status` to `accepted | modified | rejected | deferred`.

---

## Post-Implementer Diff Review (Phase D)

After the implementer makes changes and verdicts are applied (Stage 2), a targeted review pass runs on the implementer diff before convergence is evaluated.

**Trigger:** Phase D runs when both conditions hold:
- `mode == "apply"`
- The implementer made working-tree changes: `git diff <prior_round_baseline>` is non-empty, or `git ls-files --others --exclude-standard` is non-empty. (New untracked files are staged via a guarded loop before diffing — see `controller-phase-d.md` D2.)

**Scope:** Phase D dispatches every reviewer whose scope was touched by the implementer this round, on only the implementer diff (`git diff <prior_round_baseline>`). Scope is based on the §Re-Engagement Rules table above, with one refinement for `generalist` (issue #179 / SI-4 — see below):

- `generalist` runs when any file changed AND the round's change is material — the implementer's added-line count meets `review.force_round_min_new_lines` (default 50, `0` disables this gate) — OR the implementer touched `generalist`'s own prompt file (`adversarial-review/agents/reviewer-generalist.md`), which always re-triggers Phase D regardless of size (issue #179 / SI-4). Before SI-4, this bullet ran unconditionally on any changed file, like the others below still do for their own scope; see `controller-phase-d.md` D3 for the authoritative gating logic.
- `security` runs when the implementer touched a file matching `security_path_globs`.
- `architecture` runs when the implementer touched a file matching the architecture scope map. The architecture reviewer receives a scope-map-filtered subset of the implementer diff (same `fnmatch.fnmatch` convention as the main-round dispatch). Phase D does NOT use the main-round "filtered diff empty → fall back to full diff" path — architecture is simply excluded from Phase D when the filter is empty.
- `iac` runs when the implementer touched a file matching the IaC matchers (`.tf`, `.tfvars`, `.tf.json`, `pulumi.yaml` family, or CloudFormation YAML/JSON markers).
- `iac_ci` runs when the implementer touched a `.tf`, `.tfvars`, `.tf.json`, or a `.yml`/`.yaml` file under `.github/workflows/`.

Reviewers whose run-level status is `skipped` (e.g., `no-architecture-docs`, `excluded-by-reviewers-flag`) or `blocked` do NOT participate in Phase D regardless of scope match.

Reviewers in the Phase D dispatch set receive a micro-diff input only — they do NOT receive `prior_curated_issues_from_self`, `acceptance_criteria`, `changelog_inconsistencies`, or `shared_symbols`. Phase D is a fresh-eyes pass for NEW regressions introduced by the fix, not a revisit of prior issues.

**Ledger integration:** New issues found in Phase D are added to the ledger with `status=open` and `first_seen_round = N` (the current round number). Issues whose `canonical_key` matches a live (`open`, `accepted`, `modified`, `rejected`, `deferred`) ledger entry are silently skipped; a match with a `resolved` or `withdrawn` entry reopens it (same exact carry-forward as Stage 1 step 1: `status=open`, same `id`), so it counts toward `open_blocking_by_reviewer` again. Duplicate keys within one input yield one entry with the merged sources. Source attribution from the meta-critic's curated output is preserved (i.e., a Phase D security finding is attributed to `security`).

**Effect on convergence:** If Phase D adds any open issue at or above `min_severity`, the attributable reviewers will no longer be converged (per §Convergence) and the run continues to round N+1.

**Non-fatal errors:** If a Phase D reviewer returns malformed output, a warning is logged and that reviewer's output is excluded from the meta-critic (FM-6 Phase D exception). If the Phase D meta-critic returns malformed output, a warning is logged and ledger integration is skipped (FM-8 Phase D exception). A valid meta-critic response with zero curated issues is a normal no-op — no warning, no ledger update. In all Phase D error cases, the convergence check proceeds with whatever ledger state exists at that point. Phase D failures NEVER mark a reviewer `blocked` for the rest of the run.

**Why Phase D is necessary:** Without Phase D, when the implementer fixes all open issues in a single round and every reviewer converges, the convergence check (`every reviewer converged AND no open issues`) fires before any re-engaged reviewer has a chance to inspect the implementer's new code. The result is fix-induced regressions that the original reviewers would have caught — but never see. See issue #124 for the substra PR #522 case study.

---

## Post-Implementation Review (Phase C4 staleness pass)

After verdicts are applied (Stage 2) and before convergence, the controller runs
a focused pass on the implementer's micro-diff looking specifically for defects
the *fix itself* introduced: docstring/comment drift, stale error/log strings,
dead code orphaned by the fix, new TODOs, and out-of-scope creep. It reuses the
Phase C4 `post-apply-generalist` agent, additionally fed the verdicts applied
this round and the original text of each `accepted`/`modified` issue so it can
detect prose that no longer matches the changed code.

**Gating:** Controlled by `review.post_implementation_review` (default `true`;
CLI `--post-implementation-review` / `--no-post-implementation-review`). When
`false`, the C4 *review* is skipped, but C4's micro-diff persistence and
untracked-file staging still run (Phase D, the `build_reviewer_inputs.py` micro-diff load, and the new-code gate
depend on them).

**Relationship to Phase D:** Independent. Phase D (re-engagement of the full
reviewer set on the micro-diff, issue #124) is NOT gated by this flag and runs
regardless. The post-implementation review is a lighter, staleness-focused triage
that feeds findings straight to the ledger (canonical-key dedup + vocabulary
validation), not through the meta-critic.

**Bounding:** Fires at most once per round; its findings are ordinary open ledger
issues counted against `max_rounds` like any other path. No round counter reset.

**Attribution and convergence:** C4 findings are attributed to `reviewer:
generalist`, so in subsequent rounds the generalist receives them in
`prior_curated_issues_from_self` and must emit `prior_issue_actions` for each. In
high-churn repos (e.g. auto-generated docstrings or heavy prose churn) this can
add open issues each round and slow convergence — bounded by `max_rounds`, not an
infinite loop. Such repositories may set `post_implementation_review: false` to
preserve fast convergence. `low`/`info` C4 findings below `min_severity` are
filtered before re-engaging reviewers, so they do not by themselves prevent
convergence.

---

## Forced Round on New Implementer Code (post-Phase-D gate)

Phase D reviews the implementer's micro-diff with *narrow* context (the micro-diff only — no prior issues, no acceptance criteria). When Phase D's narrow pass finds nothing actionable and the run would otherwise converge, substantial new code the implementer wrote can still terminate the run without ever receiving a *full-PR-context* reviewer pass. This gate closes that window (issue #151).

**Trigger:** Evaluated in the controller's Convergence / cap check, inside the converged branch only. The gate forces one more round (does not STOP) when ALL hold:
- The run would otherwise converge (every reviewer converged/skipped/blocked AND no open issue ≥ `min_severity`).
- `review.force_round_min_new_lines > 0` (default `50`; `0` disables the gate).
- `count_added_lines(git diff <prior_round_baseline>)` ≥ `force_round_min_new_lines`. This measures all uncommitted additions since `prior_round_baseline` (the HEAD commit captured before the implementer ran); in forced follow-up rounds it can include prior rounds' working-tree changes, not strictly only the current round's additions.
- `N < max_rounds` (the gate never pushes past the round cap).
- Applies in apply mode only; in dry-run mode `implementer_added_lines_this_round` is set to `0` and the gate never fires.

**Effect:** The next round runs normally. Its `build_reviewer_inputs.py reviewers` call loads round N's persisted micro-diff (`implementer-micro-diff-round-N.json`) and passes it to the generalist/security/architecture reviewers as `implementer_changes_this_round`, so the new code is reviewed in full-PR context. No new review path is added — the gate only ensures the round happens.

**Relationship to Phase D:** Complementary, never overlapping. If Phase D finds an open issue ≥ `min_severity`, the run is not converged and continues to N+1 on its own; the gate is never reached. The gate fires only when Phase D came up empty.

**Termination:** `max_rounds` is the hard backstop. The gate does not self-terminate via a zero-added-lines count: because the implementer edits the working tree without committing, `git diff <prior_round_baseline>` in a forced follow-up round still includes the prior round's uncommitted additions, so `implementer_added_lines_this_round` stays above the threshold and the gate re-fires each round until `max_rounds`. Rely on `max_rounds` as the termination guarantee, not on the count falling to zero.

---

## Run Outcomes

| Outcome | Condition |
|---------|-----------|
| `incomplete` | A primary reviewer (`generalist` or `security`) that was eligible this run (final status not `skipped`) ended `blocked`, so a core dimension produced no coverage. Evaluated FIRST — takes precedence over `degraded`, every `converged-*` outcome, and `cap-hit`. |
| `degraded` | A *non-primary* reviewer (`architecture`/`iac`/`iac_ci`) eligible this run whose scope genuinely matched (iac/iac_ci detected; architecture `scope_genuinely_matched`, NOT the fallback path) ended `blocked`, so a triggered dimension produced no coverage. No primary is blocked. Takes precedence over `cap-hit` and every `converged-*` outcome. |
| `converged-clean` | Every reviewer converged/skipped; no open issue >= min_severity |
| `converged-with-unresolved-issues` | Converged, but >= 1 issue is `deferred` or `rejected` |
| `converged-with-blocked-reviewers` | Converged, but >= 1 *non-primary* reviewer's final status is `blocked` **and its scope did NOT genuinely match** (e.g. architecture dispatched via the best-effort fallback only) — a genuine-match block yields `degraded` instead. |
| `cap-hit` | Round cap reached with >= 1 open issue >= min_severity, or the run stopped while the last verification-gate result was a failure (even with no open ledger issue) |

(The order of rows above is a reference list, not the authoritative ordered evaluation. The authoritative first-match ordering lives in `references/controller-terminal.md` §Terminal summary: `incomplete` → `degraded` → `cap-hit` → `converged-with-blocked-reviewers` → `converged-with-unresolved-issues` → `converged-clean`.)
