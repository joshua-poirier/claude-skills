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

---

## Step 1 — Read open issues

Read the curated issue list provided by the controller: all issues with `status: open`, including `id`, `severity`, `title`, `explanation`, `suggestion`, and `location`.

**Critical: Do NOT filter by severity** — all open issues are offered to the implementer regardless of `min_severity`. Severity filtering is the controller's responsibility at convergence time, not here.

---

## Step 2 — For each open curated issue, choose a verdict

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

## Step 4 — Write all verdicts to file

After handling every open issue, write the complete verdict array to `verdicts_path` (`.adversarial-review/verdicts-round-N.json`), where `N` is the current round number:

```json
[
  { "issue_id": "AR-20260504T153022-001", "verdict": "accepted" },
  { "issue_id": "AR-20260504T153022-002", "verdict": "rejected", "justification": "..." },
  { "issue_id": "AR-20260504T153022-003", "verdict": "modified", "implementer_notes": "..." }
]
```

**Every open issue MUST have a verdict entry in this file.** Missing verdicts cause the controller to fail the round. The controller reads this file in phase C to apply verdict-driven ledger transitions — writing directly to `ledger.json` is never correct.
