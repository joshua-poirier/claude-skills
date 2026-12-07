## Phase 4 — Adversarial review [Haiku]

**Progress signal:**
```
Phase 4 / 6 — adversarial review…
```

Invoke the `adversarial-review:adversarial-review` skill in the current
session, with override args including `--base <pr_base>` (substitute the
literal resolved value for `<pr_base>`). Quote that substituted value per
`adversarial-review`'s own Step 1 quoting rule — single-quoted when composing
its Bash invocation of `init_run.py` — not this file's double-quoting
convention. Without `--base`, the skill diffs against its default
`origin/main`, the wrong base for a stacked `/epic-pickup` node.

Wait for it to complete before proceeding.

The session model only runs the thin entry-point shim (argument parsing, base ref resolution, init); Haiku is sufficient for the shim.

Record telemetry per Step 4 around this invocation (not the skill's internal
dispatches): `--phase phase4 --purpose adversarial-review-shim --model haiku`,
`--prompt-bytes` the fixed invocation line's length, `--output-bytes` the
length of the documented terminal output it reaches. Status `success` if it
reaches one (its terminal summary, or an empty-diff, no-eligible-reviewers, or
dry-run exit), `failure` if it raises an uncaught error, is interrupted, or
never reaches a documented stopping point.

When the invocation returns, record `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" update-phase --run-dir ".context/runs/$RUN_ID" --phase phase4 --status success` so `current-phase` can move past Phase 4.

**Progress signal:**
```
Adversarial review complete.
```
