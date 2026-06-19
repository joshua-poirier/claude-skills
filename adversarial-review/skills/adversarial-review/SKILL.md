---
name: adversarial-review
description: Use when the user invokes /adversarial-review or asks to review the current branch changes.
---

## Overview

Thin entry-point shim: parse overrides → init run state → hand off to `review-loop-controller`. Owns no reviewer dispatch, curation, or ledger logic.

## Role and Boundaries

This is a thin shim. Its only jobs are **parse → init → hand off**. Do not perform reviewer dispatch, issue curation, ledger work, or implementer work here. All of that is owned by downstream skills.

**Why these boundaries matter (failure modes if over-reach occurs):**

1. **Performing reviewer dispatch here** — Invoking any reviewer agent or building diff context in the entry-point bypasses the `review-loop-controller`'s round cap enforcement and Phase B ledger reconciliation. The controller cannot enforce re-engagement rules (see `references/iteration-policy.md`) on a round it never initiated.

2. **Forgetting to wipe `.adversarial-review/` before init** — Stale `ledger.json` or `verdicts-round-N.json` from a prior run bleeds into the new run's Phase B reconciliation. The controller would treat prior-run closed issues as still-open carry-forwards, producing ghost issues and incorrect convergence evaluation. v1 has no resume-from-crash support; the wipe must be unconditional.

3. **Skipping the `.gitignore` guard** — Without it, a user doing `git add .` could accidentally commit intermediate state (reviewer outputs, verdicts, ledger blobs), polluting version history and exposing internal review findings in PRs.

---

## Step 1 — Parse per-run overrides

| Override | Effect |
|----------|--------|
| `--base <ref>` | Override base ref for this run |
| `--no-comment` | Force `publish_summary=never`; publish status will be `skipped:disabled` |
| `--max-rounds N` | Override round cap |
| `--reviewers a,b,c` | Run a subset of reviewers (e.g. `generalist,security`) |
| `--dry-run` | Inspection-only: no file edits, no publish, stops after first curation |
| `--strict-head` | Turn HEAD drift warning into a hard abort; useful for CI |
| `--post-implementation-review` | Force the post-implementation review pass ON for this run |
| `--no-post-implementation-review` | Force the post-implementation review pass OFF for this run |

Note: `--no-post-implementation-review` disables only the Phase C4 staleness pass;
the Phase D micro-diff pass (post-implementer re-engagement, issue #124) runs
regardless and is not affected by this flag. See Decision D3.

If no arguments are provided, apply defaults from `.adversarial-review.yaml` or built-in defaults.

---

## Step 2 — Resolve base ref

Use `adversarial-review/scripts/resolve_base_ref.py` `resolve_base_ref()`. Priority order:

1. `--base <ref>` flag (if provided)
2. `review.base_ref` from `.adversarial-review.yaml`
3. `origin/main`

Verify the resolved ref exists locally:

```bash
git rev-parse --verify <base_ref>
```

If the exit code is non-zero, fail immediately per FM-1 in `adversarial-review/references/failure-modes.md`:

```
Base ref '<ref>' not found locally. Run `git fetch origin` then retry, or pass `--base <ref>` to specify a different base.
```

The plugin never auto-fetches. Do not make any network calls to recover from a missing ref.

---

## Step 3 — Wipe and initialise run state

Wipe first to prevent stale state from a previous run bleeding into this one (see failure mode 2 above):

```bash
rm -rf .adversarial-review && mkdir .adversarial-review
```

Write `.adversarial-review/run.json`:

```json
{
  "run_id": "<YYYYMMDDTHHmmss UTC>",
  "base_ref": "<resolved ref>",
  "head_sha": "<output of git rev-parse HEAD>",
  "started_at": "<ISO-8601 timestamp>",
  "mode": "apply | dry-run",
  "publish_summary": "auto | always | never",
  "current_round": 1,
  "max_rounds": <N from --max-rounds flag, or value from .adversarial-review.yaml review.max_rounds, or 5 if neither set>,
  "reviewers": <parsed list from --reviewers flag, e.g. ["generalist","security"]; or list from .adversarial-review.yaml review.reviewers if flag was not passed and config sets it; or null if neither is set>,
  "strict_head": <true if --strict-head was passed, false otherwise>,
  "post_implementation_review": <true if --post-implementation-review; false if --no-post-implementation-review; else .adversarial-review.yaml review.post_implementation_review; else true>
}
```

Set field values from the parsed overrides:

- `mode`: `"dry-run"` if `--dry-run` was passed, otherwise `"apply"`
- `publish_summary`: `"never"` if `--no-comment` was passed; otherwise read from `.adversarial-review.yaml` `review.publish_summary`, defaulting to `"auto"`
- `current_round`: always `1` (the controller owns round transitions)
- `head_sha`: output of `git rev-parse HEAD` captured at the moment of init (after the wipe and mkdir)
- `strict_head`: `true` if `--strict-head` was passed, otherwise `false`
- `post_implementation_review`: `false` if `--no-post-implementation-review` was passed; `true` if `--post-implementation-review` was passed; otherwise read from `.adversarial-review.yaml` `review.post_implementation_review`, defaulting to `true`. (If both flags are passed, `--no-post-implementation-review` wins — the safer, more explicit opt-out. When both are detected, emit a warning: `"Warning: both --post-implementation-review and --no-post-implementation-review were passed; --no-post-implementation-review takes precedence."` before setting the value.)

---

## Step 4 — Ensure `.adversarial-review/` is gitignored

```bash
grep -q '.adversarial-review/' .gitignore 2>/dev/null || echo '.adversarial-review/' >> .gitignore
```

This must run on every invocation, not just the first, in case `.gitignore` was modified or the file was deleted between runs. The working directory contains intermediate JSON blobs that must never enter version history.

---

## Step 5 — Hand off to review-loop-controller

Invoke the `review-loop-controller` skill. Pass the path to `.adversarial-review/run.json` as the run configuration source.

Do not proceed further in this skill. The controller owns all subsequent logic: context building, reviewer dispatch, meta-critic curation, ledger reconciliation, implementer invocation, convergence evaluation, and publish.
