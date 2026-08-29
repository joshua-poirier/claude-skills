# ticket-pickup/scripts

Python helper scripts used by the ticket-pickup plugin.

## Scripts

| Script | Purpose |
|--------|---------|
| `auto_commit.py` | Wraps `git commit` (message read from a file via `-F`) + `git push` with a hook-rejection retry (re-stages exactly the files that were staged for the commit and retries once) and fail-soft reporting (prints a JSON status instead of silently proceeding on a still-failing or unstaged commit). Assumes CWD is the repo root. Used by Phase 5's loop-review sub-agent. |
| `telemetry.py` | Records per-sub-agent-call metrics (model tier, phase/purpose, elapsed time, prompt/output byte counts, status) under `.context/runs/<run-id>/metrics.jsonl`, and computes the current working-set byte total from `.context/`'s known artifact files on demand via `summarize`. Stores only identifiers and byte counts — never prompt/output text — so credentials and raw ticket/PR content cannot appear in the metrics file. Fail-soft: every subcommand prints JSON and never raises. Used by every phase's telemetry pointer (Step 4). |
| `classify_profile.py` | Classifies a ticket into one of four review profiles (`standard`, `data-security`, `cross-service`, `architecture`) from keyword signals in its text, and returns the matching `adversarial-plan-review` `--reviewers` subset plus a rationale as JSON. `--full-review` forces `architecture` unconditionally; empty/unreadable ticket text fails safe to `architecture`. Used by Phase 2 before invoking `/adversarial-plan-review`. |

## Tests

```bash
cd ticket-pickup/scripts
pytest tests/ -v
```
