# Output Schema Reference

This file is the single source of truth for all JSON data structures used in the adversarial-plan-review plugin. Agent prompts and the controller skill reference this file directly instead of defining schemas inline.

> For per-agent responsibilities and Must-do/Must-NOT-do constraints, see `references/contracts.md`. For catalogued error conditions and controller behaviour on failure, see `references/failure-modes.md`.

---

## 1. Raw Reviewer Issue (per-reviewer agent output)

Each reviewer agent (triage, completeness, feasibility, alternatives, scope, risk) emits a single JSON object with this shape.

```json
{
  "reviewer": "triage | completeness | feasibility | alternatives | scope | risk",
  "issues": [
    {
      "source_issue_id": "string — unique within this payload and round",
      "severity": "critical | high | medium | low | info",
      "title": "string — one line",
      "explanation": "string — why this matters for the plan",
      "suggestion": "string — concrete improvement to the plan",
      "location": {
        "section": "string — plan section heading (e.g., 'Task 3: Implement auth')",
        "excerpt": "string — verbatim quote from the plan (≤ 200 chars)"
      }
    }
  ],
  "prior_issue_actions": [
    {
      "issue_id": "APR-<timestamp>-<seq> — stable ID from controller",
      "disposition": "still_applies | superseded | withdrawn",
      "replacement_source_issue_id": "string — required when disposition=superseded; must match a source_issue_id in issues[]",
      "justification": "string — required when disposition=withdrawn"
    }
  ]
}
```

**Rules:**

- `prior_issue_actions` is present only when the controller provided prior curated issues to revisit.
- One action per prior issue provided — omitting an action causes the controller to mark the reviewer `blocked` with reason `missing-prior-issue-actions`.
- `replacement_source_issue_id` must reference a `source_issue_id` in the same payload's `issues[]`; a dangling reference causes `blocked`.
- Reviewers do NOT compute `excerpt_fingerprint` or `canonical_key`.

---

## 2. Meta-Critic Output

The meta-critic agent consolidates raw reviewer issues into a deduplicated, prioritized list.

```json
{
  "curated_issues": [
    {
      "root_cause_category": "string — from reviewer-domains.md vocabulary",
      "severity": "critical | high | medium | low | info",
      "title": "string — one line",
      "explanation": "string — merged explanation",
      "suggestion": "string — merged concrete improvement",
      "location": {
        "section": "string — plan section heading",
        "excerpt": "string — verbatim quote from the plan (≤ 200 chars)"
      },
      "sources": [
        {
          "reviewer": "completeness | feasibility | alternatives | scope | risk",
          "source_issue_id": "string",
          "round": "integer"
        }
      ]
    }
  ],
  "round_summary": "string — one paragraph narrative",
  "conflicts_resolved": [
    {
      "conflicting_sources": [
        { "reviewer": "string", "source_issue_id": "string" }
      ],
      "resolution": "string — how the conflict was resolved"
    }
  ]
}
```

**Rules:**

- `root_cause_category` MUST be from `references/reviewer-domains.md`.
- `conflicts_resolved` may be an empty array when no conflicts arose this round.
- The meta-critic does NOT assign `id`, `canonical_key`, or `excerpt_fingerprint`.

---

## 3. Plan-Reviser Output

The plan-reviser agent receives the curated issue ledger and emits a verdict for each issue. In `apply` mode it edits the plan file directly; in `dry-run` mode it emits `revised_content` instead so the caller can preview the change without touching the file.

The object below shows all possible fields. `implementer_notes` and `revised_content` are mutually exclusive — exactly one appears per accepted/modified verdict depending on mode; never both.

```json
{
  "verdicts": [
    {
      "issue_id": "APR-<timestamp>-<seq> — copied verbatim from findings[i].id; do not mint new IDs",
      "root_cause_category": "string — copied verbatim from curated issue",
      "title": "string — copied verbatim from curated issue title",
      "verdict": "accepted | modified | rejected | deferred",
      "implementer_notes": "string — apply mode only; required when verdict is accepted or modified; 1-2 sentences describing what was changed in the plan file",
      "revised_content": "string — dry-run mode only; required when verdict is accepted or modified; the full rewritten plan section or task text",
      "justification": "string — required when verdict is rejected or deferred",
      "evidence": "object — required when verdict is rejected; optional when deferred. {\"kind\": \"plan-quote | ticket-quote | repo-ref\", \"value\": \"verbatim excerpt, or path / path:line for repo-ref\"}"
    }
  ],
  "revision_summary": "string — overall narrative of what changed and why"
}
```

**Rules:**

- One verdict per curated issue provided — omitting a verdict causes the controller to treat the issue as unresolved.
- `implementer_notes` is required when `verdict` is `accepted` or `modified` and `run.mode` is `apply`; omit otherwise.
- `revised_content` is required when `verdict` is `accepted` or `modified` and `run.mode` is `dry-run`; omit otherwise.
- `justification` is required when `verdict` is `rejected` or `deferred`; optional otherwise.
- `evidence` is required on `rejected` and may be present on `deferred`. The controller validates it after Phase 4 and only warns — it never blocks or re-dispatches. `plan-quote` must be a verbatim substring of the pre-revision plan (the input `plan.content`, never text re-read after an Edit); `ticket-quote` a verbatim substring of the ticket body (only when ticket context was supplied); `repo-ref` an existing relative path at the repo root (`path` or `path:line[-line]`). Quote matching is whitespace-insensitive.
- Copy `root_cause_category` and `title` verbatim from the curated issue — do not rephrase.
- The plan-reviser writes the full §3 output object (including `revision_summary`) to `.adversarial-plan-review/verdicts-round-{N}.json`.
- When no open findings are provided, emit `{"verdicts": [], "revision_summary": "No findings to evaluate this round."}` — `revision_summary` is always required.
- If `run.mode` is absent or not one of `apply | dry-run`, treat it as `apply`.
- When `verdict` is `accepted` or `modified` and the required field (`implementer_notes` in apply mode, `revised_content` in dry-run mode) is absent, the controller marks the run `blocked` with reason `missing-required-verdict-field`.

---

## 4. Curated Issue (controller-owned ledger record)

The controller promotes meta-critic output into stable ledger records with computed identity fields.

```json
{
  "id": "APR-<run-timestamp>-<seq>",
  "canonical_key": "sha1:<hex>",
  "root_cause_category": "string — from reviewer-domains.md",
  "severity": "critical | high | medium | low | info",
  "title": "string",
  "explanation": "string",
  "suggestion": "string",
  "location": {
    "section": "string",
    "excerpt": "string",
    "excerpt_fingerprint": "sha1:<hex>"
  },
  "sources": [...],
  "status": "open | accepted | modified | rejected | deferred | resolved | withdrawn",
  "first_seen_round": "integer",
  "last_seen_round": "integer"
}
```

### 4.1 ID Format

```
APR-<run-timestamp>-<seq>
```

- `run-timestamp`: `YYYYMMDDTHHmmss` in UTC (e.g., `20260510T143022`).
- `seq`: zero-padded to 3 digits, incrementing per issue within the run (e.g., `001`, `002`, `042`).

Example: `APR-20260510T143022-001`

### 4.2 canonical_key Computation (controller only)

```
canonical_key = sha1(section + "|" + root_cause_category + "|" + excerpt_fingerprint)
```

where:

```
excerpt_fingerprint = sha1(normalize(excerpt))
```

**Normalization** collapses all whitespace runs to single spaces and strips leading/trailing whitespace.

The controller is the only component that computes `canonical_key` and `excerpt_fingerprint`. Reviewer agents and the meta-critic must not compute or emit these fields.

---

## 5. Run State Files

Two files under `.adversarial-plan-review/` track mutable run state. Both are managed exclusively by the controller.

### run.json

```json
{
  "run_id": "YYYYMMDDTHHmmss",
  "plan_path": "string — absolute path to the plan file under review",
  "started_at": "ISO-8601 UTC timestamp with trailing Z (e.g. 2026-05-10T14:30:22Z)",
  "mode": "apply | dry-run",
  "current_round": "integer",
  "max_rounds": "integer — round cap for this run",
  "reviewers": "array of strings — reviewer names active for this run (e.g. [\"completeness\", \"risk\"])",
  "allow_large": "boolean — true if --allow-large was passed",
  "skip_below": "integer | null — value of --skip-below, null if not passed",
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

The Step 6 gate threshold is a fixed constant (300), not user-configurable; see `adversarial-plan-review/scripts/gate.py`.

### ledger.json

A JSON array of Curated Issue objects (schema §4). The controller rewrites `ledger.json` at the end of each round, reflecting status updates. The `run_id` in `run.json` is the timestamp component embedded in every curated issue `id` for that run (e.g. `run_id: "20260510T143022"` → issue ids `APR-20260510T143022-001`, etc.).

---

## 6. Run Metrics Record (durable log)

Written once per run to `adversarial-plan-review-log/<run_id>.json` (committed
by default; opt out by gitignoring). One file per run keeps writes
conflict-free across worktrees and developers. The record is metrics-only — no
plan content.

Assembled and written by `adversarial-plan-review/scripts/run_metrics.py`
(`build_record` → `write_record`). The envelope below is **shared** with the
`adversarial-review` plugin and the two `run_metrics.py` copies must stay
byte-identical; only the `detail` block and `outcome` vocabulary differ per
plugin.

```json
{
  "schema_version": "1",
  "run_id": "20260604T143022",
  "ts": "2026-06-04T14:35:10Z",
  "plugin": "adversarial-plan-review",
  "mode": "apply | dry-run",
  "outcome": "revised | no-findings | dry-run | decompose-required | integrity-violation | skipped-small",
  "tokens": null,
  "detail": {
    "gate": {
      "estimated_loc_total": 340,
      "threshold": 300,
      "allow_large": false,
      "skip_below": null,
      "gated": true,
      "overridden": false,
      "skipped": false,
      "estimator_failed": false
    },
    "plan_path": ".context/implementation-plan.md",
    "reviewers_configured": ["completeness", "feasibility", "alternatives", "scope", "risk"],
    "skipped_reviewers": [],
    "triage_findings": 3,
    "agent_dispatches": 7,
    "issue_counts": {
      "total": 5,
      "by_severity": {"critical": 1, "high": 2, "medium": 1, "low": 1, "info": 0}
    },
    "verdicts": {"accepted": 3, "modified": 1, "rejected": 1, "deferred": 0},
    "verdict_detail": [
      {
        "issue_id": "APR-20260604T143022-004",
        "verdict": "rejected",
        "root_cause_category": "scope-gold-plating",
        "justification": "...(over 300 chars: cut at a word boundary, ends with …)",
        "evidence_ok": true
      }
    ],
    "unsupported_rejections": 0,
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
    },
    "config_warnings": [],
    "models_resolution_source": "config | default-fallback"
  }
}
```

**Field notes:**

- `tokens` is reserved (always `null` in schema_version 1).
- `detail.plan_path` is relative to the repo root; a plan outside the repo
  records only its file name. `run.json` keeps the absolute path.
- `verdict_detail` has one entry per `rejected`/`deferred` verdict; it is `[]`
  (and `unsupported_rejections` is `0`) when Phase 4 did not run.
  `unsupported_rejections` counts `rejected` verdicts whose `evidence` failed
  validation, and is `null` if the validator itself failed (distinguishing
  "not validated" from "zero unsupported"). `justification` is persisted
  verbatim up to 300 chars (longer text is cut at the last whitespace within
  the first 300 chars, or hard-cut to 299 chars when there is none, and ends
  with `…`) into the committed log, so reviser justifications must not
  contain credentials or hostnames.
- `agent_dispatches` = estimator (1) + triage (1) + N specialist reviewers +
  meta-critic (1) + plan-reviser (1). The estimator runs unconditionally
  before Phase 1 on every invocation, so its dispatch is counted on every
  outcome. On a `no-findings` or `dry-run` outcome the plan-reviser does not
  run, so it is not counted. On `decompose-required`, only the estimator ran
  (see below).
- `verdicts` is `null` for the `no-findings` and `dry-run` outcomes (the
  plan-reviser never ran); it is an object only for `revised`.
- `outcome` mapping: `revised` = Phase 4 completed; `no-findings` =
  empty-findings guard; `dry-run` = `--dry-run` exit after Phase 3;
  `decompose-required` = Step 6 gate halted the run before Phase 1;
  `skipped-small` = Step 6 skip (`--skip-below`) halted the run before Phase 1;
  `integrity-violation` = a Working-tree integrity guard trip at any of the
  five dispatch sites (claude-skills#422).
- Emitted at all six terminal exits (empty-findings, dry-run, post-Phase-4,
  gate-halted, skipped-small, integrity-violation), exactly once per run.
- `detail.gate` is present on **every** outcome (including
  `decompose-required`), not only when gated — it always records what Step 6
  decided. Exception: `integrity-violation` fired at the Step 6 estimator
  dispatch site (either the before-dispatch or the after-return guard check
  bracketing the estimator) has no `detail.gate` — the field is absent/`null`
  there, since the gate hasn't been computed yet at that point in the run.
  `integrity-violation` fired at any of the other four guard sites (Phase
  1-4) is unaffected — Step 6 always completes before those run, so
  `detail.gate` is present as normal.
- `detail.gate.estimated_loc_total` is `null` when `estimator_failed` is
  `true` (no estimate was produced).
- On `decompose-required`, `agent_dispatches` = 1 (the estimator only —
  Phases 1-4 never ran), `reviewers_configured` is still the configured list
  from `run.json`, `skipped_reviewers` = `[]`, `triage_findings` = `0`,
  `issue_counts.total` = `0` (all severities `0`), `verdicts` = `null`.
- On `skipped-small`, `agent_dispatches` = 1, `triage_findings` = `0`,
  `issue_counts.total` = `0`, `verdicts` = `null` (same shape as
  `decompose-required`).
- `models_resolution_source` distinguishes a successful config-driven
  resolution (which may still carry per-key fallback warnings in
  `config_warnings`) from a total `resolve_model.py` failure — both otherwise
  look identical (`config_warnings: []`, `models_resolved` equal to
  `DEFAULT_MODELS`).

---

## 7. Estimator Output (Step 6 gate signal)

The estimator agent (`adversarial-plan-review:estimator`) produces a change-size signal vector, dispatched once per run before Phase 1.

```json
{
  "estimated_loc_total": 340,
  "tasks": [
    {
      "task": "Task 3: Implement auth middleware",
      "estimated_loc": 180,
      "files": ["src/auth/middleware.py"]
    }
  ]
}
```

**Rules:**

- The estimator does not compute `gated` or `overridden` — that decision belongs to the controller (see `adversarial-plan-review/scripts/gate.py::evaluate_gate`), applied against the fixed threshold (300) and `run.json`'s `allow_large`.
- The controller prints `tasks` sorted by `estimated_loc` descending as split candidates in the `decompose-required` terminal state. The estimator emits `tasks` in plan order; sorting is the controller's job, not the estimator's.
- `estimated_loc_total` MUST equal the sum of `tasks[].estimated_loc`. The controller validates this and treats a mismatch as an estimator failure (fail-open).
