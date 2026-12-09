## Phase 4 — Adversarial review [Haiku]

Invoke the `adversarial-review:adversarial-review` skill in the current
session, with override args including `--base <pr_base>` (substitute the
literal resolved value for `<pr_base>`). Quote that substituted value per
`adversarial-review`'s own Step 1 quoting rule — single-quoted when composing
its Bash invocation of `init_run.py` — not this file's double-quoting
convention. Without `--base`, the skill diffs against its default
`origin/main`, the wrong base for a stacked `/epic-pickup` node.

Wait for it to complete before proceeding.

The session model only runs the thin entry-point shim (argument parsing, base ref resolution, init); Haiku is sufficient for the shim.
