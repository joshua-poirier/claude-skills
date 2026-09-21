# ticket-pickup/scripts

Python helper scripts used by the ticket-pickup plugin.

## Scripts

| Script | Purpose |
|--------|---------|
| `auto_commit.py` | Wraps `git commit` (message read from a file via `-F`) + `git push` with a hook-rejection retry (re-stages exactly the files that were staged for the commit and retries once) and fail-soft reporting (prints a JSON status instead of silently proceeding on a still-failing or unstaged commit). Assumes CWD is the repo root. Used by Phase 5's loop-review sub-agent. |
| `telemetry.py` | Records per-sub-agent-call metrics (model tier, phase/purpose, elapsed time, prompt/output byte counts, status) under `.context/runs/<run-id>/metrics.jsonl`, and computes the current working-set byte total from `.context/`'s known artifact files on demand via `summarize`. Stores only identifiers and byte counts — never prompt/output text — so credentials and raw ticket/PR content cannot appear in the metrics file. Fail-soft: every subcommand prints JSON and never raises. Used by every phase's telemetry pointer (Step 4). |
| `run_state.py` | Writes/reads a versioned `run.json` per run directory (schema version, source, ticket/epic, base SHA, per-phase success/failure/started, artifact SHA-256 hashes, and an optional `loop_review` key recording Phase 5's final tier/trigger/rounds/outcome via `record-loop-decision`), including `update-base-sha` to refresh the recorded base SHA right before Phase 5 dispatches so a later resume check compares against the git state Phase 5 actually started from, not the state before Phase 3/4's own commits. Detects a resumable prior run (ticket, schema, and base SHA match; phase5 `started` or `failure`; artifacts unchanged since) via `find-resumable` — any run-state dir that fails validation (corrupt JSON, schema mismatch, base SHA drift, changed/missing artifacts) is left in place and skipped, never reused. Fail-soft like `telemetry.py`. Used by Step 3 and Phases 1, 2, 3, 5, 6. |
| `classify_profile.py` | Classifies a ticket into one of four review profiles (`standard`, `data-security`, `cross-service`, `architecture`) from keyword signals in its text, and returns the matching `adversarial-plan-review` `--reviewers` subset plus a rationale as JSON. `--full-review` forces `architecture` unconditionally; empty/unreadable ticket text fails safe to `architecture`. Used by Phase 2 before invoking `/adversarial-plan-review`. |
| `loop_tier.py` | Decides which model tier (`sonnet` by default, `opus` on an elevated risk profile) Phase 5's loop-review sub-agent starts at (`initial-tier`), and whether a loop that hit its round cap without converging should escalate to `opus` (`escalate`) — `opus` itself has nowhere higher to escalate to. Reuses `classify_profile.py`'s profile vocabulary rather than duplicating it. Used by Phase 5 before each dispatch attempt. |
| `ticket_read.py` | Fetches a ticket (and optional epic) via `gh issue view` and writes `.context/ticket.md` in Phase 1's fixed format — a mechanical step run directly in the orchestrating session, not a sub-agent dispatch. |
| `archive_plan.py` | Posts the implementation plan as a GitHub issue comment in Phase 3, splitting into sequential part files (each prefixed with an `Implementation Plan (part N/M):` header) when the plan exceeds GitHub's ~65,000-char per-comment limit. Best-effort — a failure is a warning, never a gate. Run directly in the orchestrating session, not a sub-agent dispatch. |
| `redact_secrets.py` | Redacts credential-shaped substrings (AWS keys, GitHub PATs, PEM/PGP key blocks, Slack tokens, Stripe keys, npm tokens, Google API keys, Bearer tokens, and labeled `key: value` secrets) from one or more files, in place. Used by Phase 6's context-builder sub-agent to sanitize untrusted PR comment/review text and plan-review excerpts before they're copied into `.context/self-improvement.md`. |
| `breakdown.py` | Decides whether a plan gated by adversarial-plan-review's Step 6 change-size gate should be split into per-task sub-issues (`decompose`) or re-run as one monolithic task via `--allow-large` (`override`) — `decompose` only when there are two or more tasks and every one is individually under threshold — and slices a single `### Task N: ...` section verbatim out of an already-written implementation plan for attaching to that task's sub-issue body. `decide()` is pure; `decompose()` and `append_checklist()` make real `gh issue create` / `gh issue edit` calls, mirroring `adversarial-plan-review/scripts/gate.py`'s separation of pure decision logic from the orchestration/side-effect layer. Used by Phase 2 step 7 to auto-resolve a `decompose-required` change-size gate. |

## Tests

```bash
cd ticket-pickup/scripts
pytest tests/ -v
```
