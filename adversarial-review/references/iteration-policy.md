# Iteration Policy

The `review-loop-controller` skill enforces the rules defined in this file.

---

## Convergence

A **reviewer** is `converged` when no `open` curated issue at or above `review.min_severity` remains attributable to it.

The **run** is `converged` when every reviewer is `converged`, `skipped`, or `blocked`, AND no `open` issue at or above `review.min_severity` remains.

Issues below `min_severity` are reported in the terminal summary but do not keep a reviewer active or block convergence.

A `blocked` reviewer is excluded from the eligible set for the rest of the run. Its absence does not prevent convergence, but the terminal summary MUST list every blocked reviewer by name.

---

## Round Cap

Default: `max_rounds: 5` (overridable in config or via `--max-rounds`).

A round is one full cycle of reviewer fan-out + meta-critic curation + optional implementer handling.

If the cap is reached with open issues at or above `min_severity`, the run terminates as **cap-hit** and reports the open issue IDs.

---

## Re-Engagement Rules

A converged reviewer re-engages only when the implementer touched files in that reviewer's scope:

| Reviewer | Re-engages when implementer touched... |
|----------|----------------------------------------|
| generalist | any changed file |
| security | files matching configured or default security path globs |
| architecture | files matching the architecture scope map |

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
- The implementer made working-tree changes: `git diff <prior_round_baseline>` is non-empty, or `git ls-files --others --exclude-standard` is non-empty. (New untracked files are staged via a guarded loop before diffing — see SKILL.md Phase D D2.)

**Scope:** Only the `generalist` reviewer runs in Phase D, on only the implementer diff (`git diff <prior_round_baseline>`). Security and architecture reviewers are not dispatched in Phase D; they remain subject to normal C4 re-engagement rules.

**Ledger integration:** New issues found in Phase D are added to the ledger with `status=open` and `first_seen_round = N` (the current round number). Issues whose `canonical_key` already exists in the ledger are silently skipped.

**Effect on convergence:** If Phase D adds any open issue at or above `min_severity`, the generalist is no longer converged (per the B5 formula) and the run continues to round N+1.

**Non-fatal errors:** If the Phase D generalist or meta-critic returns malformed output, a warning is logged and Phase D is skipped for this round. The convergence check proceeds with the pre-Phase-D ledger state.

---

## Run Outcomes

| Outcome | Condition |
|---------|-----------|
| `converged-clean` | Every reviewer converged/skipped; no open issue >= min_severity |
| `converged-with-unresolved-issues` | Converged, but >= 1 issue is `deferred` or `rejected` |
| `converged-with-blocked-reviewers` | Converged, but >= 1 reviewer's final status is `blocked` |
| `cap-hit` | Round cap reached with >= 1 open issue >= min_severity |
