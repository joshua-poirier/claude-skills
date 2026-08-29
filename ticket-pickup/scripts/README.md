# ticket-pickup/scripts

Python helper scripts used by the ticket-pickup plugin.

## Scripts

| Script | Purpose |
|--------|---------|
| `auto_commit.py` | Wraps `git commit` (message read from a file via `-F`) + `git push` with a hook-rejection retry (re-stages exactly the files that were staged for the commit and retries once) and fail-soft reporting (prints a JSON status instead of silently proceeding on a still-failing or unstaged commit). Assumes CWD is the repo root. Used by Phase 5's loop-review sub-agent. |
| `telemetry.py` | Records per-sub-agent-call metrics (model tier, phase/purpose, elapsed time, prompt/output byte counts, status) under `.context/runs/<run-id>/metrics.jsonl`, and computes the current working-set byte total from `.context/`'s known artifact files on demand via `summarize`. Stores only identifiers and byte counts — never prompt/output text — so credentials and raw ticket/PR content cannot appear in the metrics file. Fail-soft: every subcommand prints JSON and never raises. Used by every phase's telemetry pointer (Step 4). |
| `run_state.py` | Writes/reads a versioned `run.json` per run directory (schema version, source, ticket/epic, base SHA, per-phase success/failure/started, artifact SHA-256 hashes), including `update-base-sha` to refresh the recorded base SHA right before Phase 5 dispatches so a later resume check compares against the git state Phase 5 actually started from, not the state before Phase 3/4's own commits. Detects a resumable prior run (ticket, schema, and base SHA match; phase5 `started` or `failure`; artifacts unchanged since) via `find-resumable` — any run-state dir that fails validation (corrupt JSON, schema mismatch, base SHA drift, changed/missing artifacts) is left in place and skipped, never reused. Fail-soft like `telemetry.py`. Used by Step 3 and Phases 1, 2, 5, 6. |

## Tests

```bash
cd ticket-pickup/scripts
pytest tests/ -v
```
