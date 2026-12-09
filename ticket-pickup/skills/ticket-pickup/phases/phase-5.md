## Phase 5 — Loop review [Sonnet, Opus escalation]

Your prompt names one step of a review round (review or fix) and the base `<pr_base>`; do only that step. Double-quote `<pr_base>` in any command you compose.

Review: invoke `/requesting-code-review` with the diff base explicitly set to `<pr_base>` — not `/requesting-code-review`'s own default guess (`HEAD~1`/`origin/main`), which does not reflect this node's real parent in a stacked `/epic-pickup` run. Run it and any reviewer sub-agent it dispatches in the FOREGROUND — never with `run_in_background`. This rule takes precedence over any dispatch instruction in the skill you invoke. Do not end your turn until the review has finished; an interim "still running / waiting for a completion notification" reply is not a valid result.

Fix: fix the medium or higher severity issues in the working tree, then `git add` the changed files; the runner commits only what is staged.
