## Phase 3 — Implement

### Implementation

Invoke the `superpowers:subagent-driven-development` skill, passing `.context/implementation-plan.md` as the plan.

Once implementation completes, invoke `superpowers:finishing-a-development-branch`
to commit, push, and open a PR. Provide `<pr_base>` as the base branch up
front, so the skill does not guess `main`/`master` for a stacked node.
Before doing so, sanity-check that `<pr_base>` is a plausible parent for
the current branch: `git merge-base --is-ancestor "<pr_base>" HEAD` must
succeed and `git diff "<pr_base>"...HEAD --stat` must be non-empty. If
either check fails, abort the run with an error naming `<pr_base>` instead
of opening a PR against a wrong base. This run is unattended: do not
present that skill's options menu and do not wait for a reply — skip
straight to executing "2. Push and Create Pull Request" as a pre-made
choice, exactly as if the user had already answered. Create the PR as a
draft (`gh pr create --draft`); Phase 6 marks it ready. Only if `gh` reports
that the repository does not support draft PRs, create it without `--draft`;
the runner records the warning.

Only when the Phase 2 plan states the ticket makes no tracked repo change: do
the ticket's work (post the result where the ticket asks), do not push or
open a PR, and write `{"branch": "<current branch>", "pr_url": null,
"no_pr": true, "no_pr_reason": "<quote the plan statement>"}` as the output
JSON. The empty `--stat` check does not apply to this path. Keep writing
`error` for any real failure, including work that was skipped or did not
complete; `no_pr` is never a fallback for failed work.

Pass `finishing-a-development-branch` the PR body requirement up front (or
apply it afterwards with `gh pr edit --body-file`): the body must carry
`Closes #<ticket>` for the ticket the PR fully implements — never `Refs`,
which does not close it (use `Refs` only for related tickets that must stay
open). When this is a stacked node (`<pr_base>` is not `origin/main`), add one
line right after it: "Note: `Closes` only fires when the PR merges into the
default branch." Merging a stacked PR into the node below it silently disables
the keyword; see `/epic-pickup`'s "After the runner finishes" section for the
merge order and reconcile check.

For a Jira ticket (a key such as `PROJ-123`), the body names the key as plain
text, `Ticket: PROJ-123`, with no closing keyword and no stacked-node note.

**Model recommendation for implementation:** Sonnet for most plans. Upgrade to Opus when the plan requires coordinating interdependent changes across multiple files — where a change in one place constrains or invalidates changes elsewhere. Step count is not the signal; interdependency is.

The runner does not set a minimum model for implementer subagents. The `superpowers:subagent-driven-development` default stands: mechanical tasks may go to a cheaper model. The controller reviews each task, and a commit signed by the wrong model is fixed with an amend.
