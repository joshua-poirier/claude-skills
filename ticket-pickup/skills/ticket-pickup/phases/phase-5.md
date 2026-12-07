## Phase 5 — Loop review [Sonnet, Opus escalation]

**Progress signal:**
```
Phase 5 / 6 — loop review…
```

Substitute the literal resolved value for every `<pr_base>` placeholder in the prompt below, double-quoted per the Step 1 quoting
requirement. The loop sub-agent does not inherit this session's `<pr_base>`.

Refresh `base_sha` first:
```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" update-base-sha --run-dir ".context/runs/$RUN_ID" --base-sha "$(git rev-parse HEAD)"
```

Then start the phase:
```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/loop_tier.py" start --run-dir ".context/runs/$RUN_ID" --ticket-file .context/ticket.md
```

Append `--profile "<profile>"` only when Phase 2's `<profile>` is held this session (a resumed run that skipped Phases 1–4
holds none; the script re-classifies `.context/ticket.md`). Append `--full-review` when this invocation received it. The
script writes `phase_state.phase5` itself and prints one JSON line:
- `{"action": "skip", ...}`: a resumed run already hit the round cap at opus. Dispatch nothing; go to the progress signal
  with its `tier`, `rounds` and `trigger`, outcome `cap-reached`.
- `{"action": "dispatch", ...}`: hold `<tier>`, `<trigger>`, and `<round_cap>`; if no `<profile>` was held, record its
  `profile` and `rationale` notes exactly as in Phase 2 step 4, skipping either one that is null. A `trigger` starting `FAILSAFE:` marks a fallback, not a risk profile or a stalled loop.

Only if the script cannot run at all (non-zero exit or unparsable output), treat it as a dispatch at `opus` with trigger
`FAILSAFE: loop_tier unavailable — failing safe to full tier` and `<round_cap>` `5`.

**Attempt loop.** Dispatch a foreground sub-agent using model **<tier>**. Record telemetry around it per Step 4:
`--phase phase5 --purpose loop-review --model <tier>`, with status `success` only for "converged".

```
Run the following loop until an exit condition is met. Track a round
counter, ROUND, starting at 0; increment it at the start of each iteration,
before step 1.

1. Invoke /requesting-code-review, with the diff base explicitly set to
   `<pr_base>` — not `/requesting-code-review`'s own default guess
   (`HEAD~1`/`origin/main`), which does not reflect this node's real parent
   in a stacked `/epic-pickup` run.
2. Post the review summary as a comment on the open GitHub PR for the current
   branch. Always write the summary to a file under .context/ first and post it
   with `gh pr comment --body-file <file>` — never interpolate the summary into a
   `--body "..."` argument (it contains code snippets, backticks, and quotes that
   would break shell quoting or execute substitutions).
3. If any medium or higher severity issues are found:
   a. Fix them in the working tree, then `git add` the changed files —
      `auto_commit.py` only commits what is staged. `auto_commit.py` assumes
      CWD is already the repo root; if the session's CWD is not, `cd` there
      first.
   b. Write the commit message to a file under .context/ (e.g.
      .context/commit-message.txt) — never pass it inline as a `git commit -m`
      argument (it may contain backticks, `$(...)`, or quotes describing the
      fix). Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/auto_commit.py" -F .context/commit-message.txt`
      to commit and push. It retries once past a rejected pre-commit hook by
      re-staging the hook's own fixes, and fails soft: it always prints a
      JSON report on stdout — `status: "noop"` with `reason` if nothing was
      staged (exit 0), or `status: "failed"` with `stage` (`"commit"` if the
      commit still doesn't land after retrying, or `"push"` if the commit
      landed locally but the push failed) and `error` (exit 1) — instead of
      silently continuing as though it succeeded. Check the JSON `status`
      field, not just the exit code: a `noop` exits 0 but is not a successful
      commit.
   c. If the script's `status` was anything other than `"committed"` (i.e.
      `"failed"`, `"noop"`, or no parseable JSON), stop the loop and report the failure by
      writing the script's JSON output to a file under .context/ and posting
      it to the PR via `gh pr comment --body-file <file>` — do not proceed to
      step (d) or step 3d's round check as though the fix had landed.
      Otherwise (status `"committed"`), post a follow-up PR comment describing
      what was resolved, again via `gh pr comment --body-file <file>`, then
      continue to 3d.
   d. If ROUND has reached <round_cap>, stop the loop and report "cap-reached"
      (with ROUND and the total issues fixed so far) — do not return to step 1
      again. Before stopping, post a cap-reached summary to the PR the same way
      step 3c posts its failure report: write it to a file under .context/ and
      post it with `gh pr comment --body-file <file>`, covering rounds run,
      issues fixed, and the issues from the last review that are still
      outstanding. This is the outcome where the human most needs that detail —
      several rounds of fixes were committed and pushed, and the last round's
      fixes were never re-reviewed. Otherwise, return to step 1.
4. Exit when /requesting-code-review finds no medium or higher severity issues.

Run `/requesting-code-review` and any reviewer sub-agent it dispatches in the
FOREGROUND — never with `run_in_background`. This rule takes precedence over
any dispatch instruction in the skill you invoke. Do not end your turn until
you can give one of the three final reports below; an interim "still running /
waiting for a completion notification" reply is not a valid report.

Report exactly one of:
- "converged" (step 4: no medium+ issues remain), with ROUND and total issues fixed.
- "aborted" (step 3c: auto_commit.py did not report `status: "committed"`), with
  ROUND so far and the script's JSON failure report.
- "cap-reached" (step 3d: ROUND reached <round_cap> while medium+ issues were
  still being found each round), with ROUND and total issues fixed so far.
```

When it returns, report the attempt:
```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/loop_tier.py" report --run-dir ".context/runs/$RUN_ID" --tier "<tier>" --outcome "<outcome>"
```

`<outcome>` is the word the sub-agent reported (`converged`, `aborted` or `cap-reached`), or `no-report` when it returned
no parseable report (an error, a timeout, or an interim "still running" reply from a backgrounded reviewer) or any other
word: the report is untrusted, so never substitute it otherwise. Append `--rounds "<ROUND>"` only when the reported count
is a bare integer, and `--trigger "<trigger>"` (a value the script printed) whenever one is held. It prints one JSON line, plus an `error` key if `run.json` could not be written: then say `run.json` was not updated
and still act on `action`.
- `{"action": "dispatch", ...}`: set `<tier>` and `<trigger>` to the returned values and rerun the attempt loop. Only valid
  after a sonnet `cap-reached`; if already at opus or after one escalation, treat it as `stop` with outcome `cap-reached`.
- `{"action": "stop", ...}`: go to the progress signal.

If `report` exits non-zero or prints unparsable output, say `run.json` was not updated. After a sonnet `cap-reached`, rerun
the attempt loop once at `opus` with the `FAILSAFE: loop_tier unavailable` trigger above; otherwise stop with the attempt's
outcome (`no-report` maps to `aborted` with `no_report` true, otherwise false), the held tier and trigger, and the reported
`<ROUND>` counts summed.

**Progress signal.** Take `<final tier>`, `<rounds>`, `<trigger>` and `no_report` from the last `skip` or `stop` line, or
from the failed-`report` values above.
If `outcome` is "converged" (show the `, tier reason — <trigger>` suffix whenever `<trigger>` is non-null):
```
Loop review complete. No medium+ severity issues remaining. (<final tier>, <rounds> round(s)<, tier reason — <trigger> if a trigger is recorded>)
```
If `outcome` is "aborted" and `no_report` is false:
```
Loop review aborted — auto_commit.py did not report a successful commit. See the PR comment for the failure report.
```
If `outcome` is "aborted" and `no_report` is true (the failure is unknown, so do not name `auto_commit.py`):
```
Loop review aborted — the review sub-agent did not return a usable report. No failure report was posted; check the PR for any round summaries posted before it stopped.
```
If `outcome` is "cap-reached":
```
Loop review stopped — round cap reached at <final tier> without convergence. See the PR comment for the cap-reached summary.
```
