## Terminal summary

Phase 6 and Phase 2 step 7d's (`${CLAUDE_SKILL_DIR}/phases/phase-2.md`) `--epic` stop end here; the step 7d handoff runs this before invoking `/epic-pickup`
(both 7d paths record their own `variant`). Render the summary from `run.json` and telemetry, appending
`--epic <epic>` only when `--epic` was passed to this run and `--improve-review`
only when it was passed:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/summary.py" --run-dir ".context/runs/$RUN_ID" --context-dir .context --ticket <ticket>
```

Print its stdout verbatim. If it exits non-zero, prints nothing, or prints
`Terminal summary unavailable this run`, print instead:

```
Ticket pickup complete. Summary unavailable — see .context/runs/<RUN_ID>/run.json.
```
