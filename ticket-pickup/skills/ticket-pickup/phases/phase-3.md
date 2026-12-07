## Phase 3 — Archive plan + Implement [parallel]

**Progress signal:**
```
Phase 3 / 6 — archiving plan and starting implementation (parallel)…
```

Launch the archive step in the background, then proceed with implementation in the current session.

### Archive plan [background, mechanical]

This runs as a backgrounded shell command in this session, not as a
sub-agent.

Launch it as a background shell command via the `Bash` tool with
`run_in_background: true`; note the returned shell id so its output can be
retrieved after implementation completes:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/archive_plan.py" --ticket <ticket> --repo <github_repo> \
  --plan-file .context/implementation-plan.md --tmp-dir ".context/runs/$RUN_ID"
```

It handles GitHub's 65,536-char per-comment limit itself, splitting a larger
plan into comments each prefixed with an `Implementation Plan (part N/M):`
header line. It prints one JSON line on completion:
`{"status": "success", "urls": [...]}` or `{"status": "failed", "error":
"<message>"}`, and its exit code matches (`0`/`1`).

This runs in parallel with implementation. If it exits non-zero or reports
`"status": "failed"`, log a warning, record it as a `warning` note
(`plan archive failed: <error>`, Phase 2 step 4's rule), and continue —
archiving is informational, not a gate.

### Implementation [current session]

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
the keyword; see `/epic-pickup` Step 6 for the merge order and reconcile
check.

Wait for the background archive command to finish after implementation
completes, then retrieve its stdout via the background-output tool using the
noted shell id and parse the JSON line. Log its result (the posted comment
URL(s), or the warning above on failure).

Record run state:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" update-phase --run-dir ".context/runs/$RUN_ID" \
  --phase phase3archive --status success|failure
```

**Model recommendation for implementation:** Sonnet for most plans. Upgrade to Opus when the plan requires coordinating interdependent changes across multiple files — where a change in one place constrains or invalidates changes elsewhere. Step count is not the signal; interdependency is.

**Progress signal:**
```
Implementation complete. PR opened.
Plan archived to issue #<ticket>.
```

### Scope drift check [mechanical, after the PR is opened]

Once the PR is open (the Implementation block above) and the archive command
has finished, compare the branch's changed files against the plan's
`**Files:**` blocks. `<pr_base>` is the validated value from Step 1 (never
empty), double-quoted per its quoting requirement:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/scope_drift.py" --plan .context/implementation-plan.md --base "<pr_base>"
```

It prints one JSON line: `{"declared": [...], "changed": [...], "undeclared":
[...], "untouched": [...]}`, or `{"error": "..."}` on a git or plan-read
failure. If it prints `error`, prints nothing parseable, or exits non-zero,
print `Warning: scope drift check failed; continuing.` and treat `undeclared`
as unavailable. Otherwise hold the `undeclared` list for Phase 6 and print:

```
Scope drift: <N> undeclared file(s): <list>
```

(`N` is the list length), or `Scope drift: none` when it is empty. Then record
the count:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" record-scope-drift --run-dir ".context/runs/$RUN_ID" \
  --undeclared <N>
```

This check is report-only: it never blocks the run or reverts anything, and it
reports everything — `.context/` and lockfile churn included; the Phase 6
acceptance agent judges what counts as scope creep. A resumed run (Phases 1-4
skipped) holds no `undeclared` list, so treat it as unavailable there too.
