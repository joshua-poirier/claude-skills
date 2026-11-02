# Output Schema Reference

This file is the single source of truth for all JSON data structures used in the adversarial-review plugin. Agent prompts and the controller skill reference this file directly instead of defining schemas inline.

---

## 1. Raw Reviewer Issue (per-reviewer agent output)

Each reviewer agent (generalist, security, architecture, iac, iac_ci) emits a single JSON object with this shape.

```json
{
  "reviewer": "generalist | security | architecture | iac | iac_ci",
  "issues": [
    {
      "source_issue_id": "string — unique within this payload and round",
      "severity": "critical | high | medium | low | info",
      "title": "string — one line",
      "explanation": "string — why this matters",
      "suggestion": "string — concrete fix",
      "guidance_section": "string — optional; generalist only (see Rules)",
      "location": {
        "file": "string — repo-relative path",
        "side": "new | old",
        "start_line": "integer",
        "end_line": "integer"
      }
    }
  ],
  "prior_issue_actions": [
    {
      "issue_id": "AR-<timestamp>-<seq> — stable ID from controller",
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
- Reviewers do NOT compute `snippet_fingerprint` or `canonical_key`.
- `guidance_section` is optional in the schema but the **generalist MUST emit it on every issue**: the slug from `references/guidance-sections.md` of the `{#slug}` heading whose check produced the finding, copied verbatim, or `"general"` when no slugged subsection did. Other reviewers omit it. Absent means the finding did not come from the generalist.
- **Synthetic emitter:** the controller re-presents verification-gate findings (§7) to the meta-critic as a payload of this shape with `reviewer` set to `verification-gate`. That value is not a reviewer agent and never appears in a reviewer's own output, but any consumer validating this shape must tolerate it alongside the five reviewer-agent names.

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
      "suggestion": "string — merged concrete fix",
      "guidance_section": "string — optional; copied through from the generalist source(s)",
      "location": {
        "file": "string — repo-relative path",
        "side": "new | old",
        "start_line": "integer",
        "end_line": "integer"
      },
      "sources": [
        {
          "reviewer": "generalist | security | architecture | iac | iac_ci",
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
- `guidance_section` is copied through from the generalist source(s), never invented. One generalist source → copy it. Several that disagree → prefer a non-`general` value, then the first-listed generalist source. No generalist source → omit the field.
- **Synthetic `sources[].reviewer` values:** beyond the five reviewer-agent names, `sources[].reviewer` may be `verification-gate` (findings minted by the controller's verification gate — see §7) or `meta-critic` (the meta-critic's own prompt-injection self-review and `prompt_defense_missing` escalation entries — see `agents/meta-critic.md`). Any consumer enumerating `sources[].reviewer` must tolerate both.
- `conflicts_resolved` may be an empty array when no conflicts or location errors arose this round.
- The meta-critic does NOT assign `id`, `canonical_key`, or `snippet_fingerprint`.
- When a finding is discarded or reformulated due to a factual location error (the claimed `location.file` is absent from both `diff.files[].path` and `diff.files[].renamed_from` (note: a match via `renamed_from` is a tolerated pre-rename reference — reviewers are expected to use canonical `path` per the context-builder contract, but the meta-critic normalizes silently rather than treating it as an error), or the full `location.start_line..location.end_line` range does not fall within any single hunk's `start_line..end_line` for the resolved canonical `path`), a `conflicts_resolved` entry MUST be emitted regardless of whether a reformulation was found. The `resolution` string must state: what was wrong with the original location, whether a reformulation was found, and if so, the full target location (`file`, `side`, `start_line..end_line`). If a reformulated curated issue was emitted, its `sources[]` must reference the original `source_issue_id` so the provenance chain is preserved. See also: `adversarial-review/agents/meta-critic.md` Rule 8 for a worked example.

---

## 3. Curated Issue (controller-owned ledger record)

The controller promotes meta-critic output into stable ledger records with computed identity fields.

```json
{
  "id": "AR-<run-timestamp>-<seq>",
  "canonical_key": "sha1:<hex>",
  "root_cause_category": "string — from reviewer-domains.md",
  "severity": "critical | high | medium | low | info",
  "title": "string",
  "explanation": "string",
  "suggestion": "string",
  "guidance_section": "string — optional; copied from the meta-critic curated issue",
  "location": {
    "file": "string",
    "side": "new | old",
    "start_line": "integer",
    "end_line": "integer",
    "snippet_fingerprint": "sha1:<hex>"
  },
  "sources": [...],
  "status": "open | accepted | modified | rejected | deferred | resolved | withdrawn",
  "first_seen_round": "integer",
  "last_seen_round": "integer"
}
```

### 3.1 ID Format

```
AR-<run-timestamp>-<seq>
```

- `run-timestamp`: `YYYYMMDDTHHmmss` in UTC (e.g., `20260504T153022`).
- `seq`: zero-padded to 3 digits, incrementing per issue within the run (e.g., `001`, `002`, `042`).

Example: `AR-20260504T153022-001`

### 3.2 canonical_key Computation (controller only)

Computed by `canonical_key(file, root_cause_category, snippet_fingerprint)` in `adversarial-review/scripts/normalize_diff.py`, which implements:

```
canonical_key = sha1(file + "|" + root_cause_category + "|" + snippet_fingerprint)
```

where:

```
snippet_fingerprint = sha1(normalize(diff_snippet(file, start_line, end_line)))
```

**Normalization** collapses all whitespace runs to single spaces and strips leading/trailing whitespace per line.

The controller is the only component that computes `canonical_key` and `snippet_fingerprint`. Reviewer agents and the meta-critic must not compute or emit these fields.

---

## 4. Issue Verdict (implementer output)

The implementer agent emits one verdict object per issue it was asked to address. The full array is written to `.adversarial-review/verdicts-round-N.json`.

```json
{
  "issue_id": "AR-<timestamp>-<seq>",
  "verdict": "accepted | modified | rejected | deferred",
  "justification": "string — required for rejected and deferred",
  "implementer_notes": "string — required for modified, optional for accepted"
}
```

**Note:** Written as a JSON array to `.adversarial-review/verdicts-round-N.json`.

---

## 5. Run State Files

Two files under `.adversarial-review/` track mutable run state. Both are managed exclusively by the controller.

### run.json

```json
{
  "run_id": "YYYYMMDDTHHmmss",
  "base_ref": "string",
  "started_at": "ISO-8601",
  "mode": "apply | dry-run",
  "publish_summary": "auto | always | never  — resolved value for this run (never when --no-comment passed)",
  "current_round": "integer",
  "max_rounds": "integer — round cap for this run; resolved from --max-rounds flag, .adversarial-review.yaml review.max_rounds, or default 3",
  "reviewers": "array of strings | null — reviewer subset from --reviewers flag (e.g. [\"generalist\",\"security\"]), or null if flag was not passed"
}
```

### ledger.json

A JSON array of Curated Issue objects (schema §3). The controller rewrites `ledger.json` at the end of phases B and C each round, reflecting any status updates applied during that round. The `run_id` in `run.json` is the timestamp component embedded in every curated issue `id` for that run (e.g. `run_id: "20260504T153022"` → issue ids `AR-20260504T153022-001`, etc.).

---

## 6. Run Metrics Record (durable log)

Written once per run to `adversarial-review-log/<run_id>.json` (committed by
default; opt out by gitignoring). One file per run keeps writes conflict-free
across worktrees and developers. The record is metrics-only — no diff content.

Assembled and written by `adversarial-review/scripts/run_metrics.py`
(`build_record` → `write_record`). The envelope below is **shared** with the
`adversarial-plan-review` plugin and the two `run_metrics.py` copies must stay
byte-identical; only the `detail` block and `outcome` vocabulary differ per
plugin.

```json
{
  "schema_version": "1",
  "run_id": "20260604T143022",
  "ts": "2026-06-04T14:35:10Z",
  "plugin": "adversarial-review",
  "mode": "apply | dry-run",
  "outcome": "converged-clean | converged-with-unresolved-issues | converged-with-blocked-reviewers | cap-hit | incomplete | degraded | dry-run",
  "tokens": null,
  "detail": {
    "base_ref": "origin/main",
    "head_sha": "abc123",
    "head_drifted": false,
    "rounds_run": 2,
    "max_rounds": 3,
    "reviewers_configured": ["generalist", "security", "architecture", "iac", "iac_ci"],
    "skipped_reviewers": ["iac", "iac_ci"],
    "per_reviewer_rounds": {"generalist": 2, "security": 1, "architecture": 1, "iac": 0, "iac_ci": 0},
    "blocked_reviewers": [],
    "forced_rounds": [{"round": 1, "lines": 80}],
    "agent_dispatches": 11,
    "issue_counts": {
      "total": 7,
      "open": 0,
      "by_status": {"accepted": 4, "modified": 1, "rejected": 1, "deferred": 1, "resolved": 0, "withdrawn": 0}
    },
    "publish_status": "skipped:no-open-pr",
    "guidance_sections": {"crlf-text-mode": 2, "general": 1}
  }
}
```

**Field notes:**

- `guidance_sections` (optional; `adversarial-review` only — the plan-review
  controller never emits it) counts ledger issues per `guidance_section` over
  the whole run, regardless of status. Entries without the field are not
  counted; a value that is not a slug in `references/guidance-sections.md` or
  `general` counts under `"unknown"`; `{}` when no entry is tagged. Computed
  by `run_metrics.count_guidance_sections`, validated by `validate_record`.

- `tokens` is reserved (always `null` in schema_version 1). A future SI may
  backfill `{input, output, cache_read, cache_creation, total}` without a
  schema bump.
- `agent_dispatches` is a single session-local counter the controller
  increments by 1 at each Agent dispatch it makes: each main-round reviewer,
  the main-round meta-critic, the implementer invocation, the post-apply
  generalist, each Phase D reviewer, and the Phase D meta-critic. It is the
  epic's core cost multiplier (rounds × fan-out).
- `per_reviewer_rounds` counts main-round dispatches per reviewer; a reviewer
  skipped for the whole run is `0` and also listed in `skipped_reviewers`.
- Emitted only at the terminal summary (covering all four converged/cap
  outcomes) and at the dry-run stop. Degenerate pre-round exits (empty-diff,
  no-eligible-reviewers, strict-head-abort) and mid-run aborts emit nothing.

---

## 7. Verification Gate Finding Payload (ticket #234)

The verification gate (`run_verification` helper, invoked by the
review-loop-controller's Convergence / cap check in apply mode) produces a
structured finding payload for each `failed` command via
`build_verification_finding(result, anchor)`. The controller presents these to
the standard meta-critic + ledger-integration path as the issues of a synthetic
reviewer named `verification-gate`.

```json
{
  "severity": "high",
  "root_cause_category": "tooling-verification-failure",
  "title": "string — one line naming the failing command",
  "explanation": "string — the command and a truncated output tail",
  "suggestion": "string — run the command locally and fix",
  "location": {
    "file": "string — repo-relative path (the anchor)",
    "side": "new",
    "start_line": "integer",
    "end_line": "integer"
  },
  "cmd_signature": "string — '<kind>|<space-joined cmd>', used by the controller's consecutive-block counter"
}
```

**Field notes:**

- The payload deliberately **omits** `canonical_key`, `snippet_fingerprint`,
  `id`, `first/last_seen_round`, and `sources` — these are computed by the
  controller's standard ledger-integration step (§3, §3.2) on the `location`
  anchor, exactly as for any curated issue. This is why a recurring verification
  failure dedups to a single ledger issue rather than re-injecting each round.
- `cmd_signature` is the only field outside the curated-issue schema; the
  controller reads it for the early-STOP consecutive-block guard and discards it
  before ledger write.
- **Source provenance:** curated issues minted from verification-gate findings
  carry `sources[].reviewer = "verification-gate"` — a synthetic source injected
  by the controller, not a real reviewer agent. Any consumer enumerating
  `sources[].reviewer` must tolerate this value alongside the five real reviewer
  names.
