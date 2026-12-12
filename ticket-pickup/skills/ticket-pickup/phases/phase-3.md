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
choice, exactly as if the user had already answered.

Pass `finishing-a-development-branch` the PR body requirement up front (or
apply it afterwards with `gh pr edit --body-file`): the body must carry
`Closes #<ticket>` for the ticket the PR fully implements — never `Refs`,
which does not close it (use `Refs` only for related tickets that must stay
open). When this is a stacked node (`<pr_base>` is not `origin/main`), add one
line right after it: "Note: `Closes` only fires when the PR merges into the
default branch." Merging a stacked PR into the node below it silently disables
the keyword; see `/epic-pickup`'s "After the runner finishes" section for the
merge order and reconcile check.

**Model recommendation for implementation:** Sonnet for most plans. Upgrade to Opus when the plan requires coordinating interdependent changes across multiple files — where a change in one place constrains or invalidates changes elsewhere. Step count is not the signal; interdependency is.

The runner does not set a minimum model for implementer subagents. The `superpowers:subagent-driven-development` default stands: mechanical tasks may go to a cheaper model. The controller reviews each task, and a commit signed by the wrong model is fixed with an amend.
