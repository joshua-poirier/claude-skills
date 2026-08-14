# ticket-pickup/scripts

Python helper scripts used by the ticket-pickup plugin.

## Scripts

| Script | Purpose |
|--------|---------|
| `auto_commit.py` | Wraps `git commit` (message read from a file via `-F`) + `git push` with a hook-rejection retry (re-stages exactly the files that were staged for the commit and retries once) and fail-soft reporting (prints a JSON status instead of silently proceeding on a still-failing or unstaged commit). Assumes CWD is the repo root. Used by Phase 5's loop-review sub-agent. |

## Tests

```bash
cd ticket-pickup/scripts
pytest tests/ -v
```
