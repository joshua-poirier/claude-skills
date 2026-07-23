---
name: implement-review
description: Use when applying curated review findings to the working tree. Runs in the main thread after ledger reconciliation each round (apply mode only). Handles all open curated issues regardless of severity.
---

**Called by:** `review-loop-controller` after phase B each round (apply mode only).

## Rules

These constraints are derived from RED analysis. Each addresses a real failure mode.

- **Do NOT filter issues by `severity` or `min_severity`** — handle ALL open issues. Severity filtering is the controller's responsibility at convergence time; an implementer that silently skips low/info issues will cause the controller to fail the round with missing verdicts.
- **Do NOT modify `.adversarial-review/ledger.json` directly** — the controller applies verdicts to the ledger in phase C. Editing `ledger.json` directly corrupts run state and bypasses the controller's exclusive ownership of ledger transitions.
- **Do NOT skip any open issue** — every open issue must have a corresponding verdict in the output file. An issue with no verdict causes the controller to abort the round (`Implementer error: missing verdict for issue(s) <id list>`).
- **Do NOT publish GitHub comments or interact with the GitHub CLI** — publication is the controller's responsibility.
- **Do NOT write `prior_issue_actions`** — that is a reviewer-only field.
- **`root_cause_category: "mergeability-target-conflict"` issues have exactly one valid verdict: `deferred`** — never `accepted`, `modified`, or `rejected`. Resolving a live merge conflict against another branch's current tip is a human/CI decision (which side to keep, whether to re-test the combined state), not a diff-editing task; auto-resolving it risks silently reverting concurrently-merged sibling work, and `rejected` is equally wrong since the conflict is a real, deterministic fact, not a declined-to-fix judgment call. Use `justification`: `"Merge-conflict resolution against the target branch's tip is a human/CI decision outside automated diff-editing; see issue #320."`

---

## Step 1 — Read open issues

Read the curated issue list provided by the controller: all issues with `status: open`, including `id`, `severity`, `root_cause_category`, `title`, `explanation`, `suggestion`, and `location`.

**Critical: Do NOT filter by severity** — all open issues are offered to the implementer regardless of `min_severity`. Severity filtering is the controller's responsibility at convergence time, not here.

---

## Step 2 — For each open curated issue, choose a verdict

Before consulting the table below: if `root_cause_category == "mergeability-target-conflict"`, the only valid verdict is `deferred` — skip the table for this issue and use the `justification` given in the Rules section above.

| Verdict | When to use | Required extra fields |
|---------|-------------|----------------------|
| `accepted` | Applied the suggested fix as written or faithful equivalent | none |
| `modified` | Applied a partial or alternate fix | `implementer_notes` (describe what was changed) |
| `rejected` | Declined to fix | `justification` (required) |
| `deferred` | Valid issue, punting to follow-up | `justification` (required) |

Choose a verdict for **every** open issue before proceeding. Do not defer this decision to after file editing — work through all verdicts first, then apply edits.

---

## Step 3 — Apply file edits

For `accepted` and `modified` verdicts: use the Edit tool to apply changes in the working tree.

**Conflicting edits rule:** If two open issues prescribe mechanically conflicting edits:
1. Apply one as `accepted` or `modified`.
2. Record the other as `rejected` or `deferred`.
3. The `justification` MUST reference the conflicting issue by its stable `id` (e.g., `"Conflicts with AR-20260504T153022-001 which prescribes the opposite change to this line"`).

---

## Step 4 — Regression check (for each accepted or modified fix)

Before writing the verdict file, re-read each fix you applied for `accepted` or `modified` verdicts and answer these questions. If any answer reveals a gap, revise your edit before proceeding to Step 5.

**For each applied fix:**

1. **Full invariant, not just the flagged case.** Does the fix satisfy the invariant being enforced, or only the specific instance that was flagged?
   - *Example:* "I validated `len(raw_id) > 255` — but the value stored is `f"bronze-{raw_id}"`. Did I validate the right string?"
   - *Example:* "I wrapped `run_migrations()` in `try/except` — are there other calls in the same function with the same gap (e.g., the import statement, `make_engine()`)?"

2. **No new invariant violations.** Does the fix have side effects that violate a different invariant?
   - *Example:* "I switched to an in-memory store to avoid re-extraction — but does that mean writes are now non-durable when the process exits?"

3. **Execution order / data routing.** Does the fix change when things execute or how data is routed in a way that breaks a prior guarantee?
   - *Example:* "I moved validation before the DB write — but the old order meant a downstream read happened between write and validate. Does the new order leave that read operating on stale data?"

4. **Error-handling scope.** For fixes that add `try/except` or similar: does the fix cover the entire relevant code path, or only the single callsite originally flagged? Scan the surrounding function for other call sites with the same class of risk.

If a check reveals an issue, extend the fix and keep the verdict as `accepted` or `modified` (with a note in `implementer_notes`). Do not issue a verdict that claims the fix is complete when you have identified a remaining gap. If completing the fix would introduce a different invariant violation, change the verdict to `rejected` or `deferred` and describe the blocker in `justification`.

---

## Step 5 — Write all verdicts to file

After handling every open issue, write the complete verdict array to `verdicts_path` (`.adversarial-review/verdicts-round-N.json`), where `N` is the current round number:

```json
[
  { "issue_id": "AR-20260504T153022-001", "verdict": "accepted" },
  { "issue_id": "AR-20260504T153022-002", "verdict": "rejected", "justification": "..." },
  { "issue_id": "AR-20260504T153022-003", "verdict": "modified", "implementer_notes": "..." }
]
```

**Every open issue MUST have a verdict entry in this file.** Missing verdicts cause the controller to fail the round. The controller reads this file in phase C to apply verdict-driven ledger transitions — writing directly to `ledger.json` is never correct.

> The controller also feeds your `accepted`/`modified` verdicts (with the
> original issue text) to the post-implementation review pass (Phase C4), which
> checks whether your fixes left any docstring, comment, error message, or
> related code describing the pre-fix behaviour. Keeping prose in sync with the
> code you change reduces findings on that pass.
