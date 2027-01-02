## Phase 2 — Implementation plan

**Progress signal:**
```
Phase 2 / 6 — writing implementation plan…
```

This phase runs in the current session.

1. Read `.context/ticket.md`.
2. Invoke the `superpowers:writing-plans` skill, providing the ticket content as context.
   If the ticket needs no tracked repo change (it only asks for work done outside the repo, such as posting a result), the plan must say so in one sentence containing the words "no tracked repo change"; /ticket-pickup quotes it as the `no_pr_reason`.
3. After `writing-plans` completes, locate the produced plan file:
   - If `.context/implementation-plan.md` was written, use it.
   - Otherwise, if `docs/plans/` exists, find the most recently modified `.md` file under it and copy it:
     ```bash
     [ -d docs/plans ] && cp "$(ls -t docs/plans/*.md 2>/dev/null | head -1)" .context/implementation-plan.md
     ```
   - If neither location contains a plan, write the plan content directly to `.context/implementation-plan.md`.
4. Classify the review profile (risk-adaptive). Run:
   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/classify_profile.py" --ticket-file .context/ticket.md
   ```
   (append `--full-review` if `--full-review` was passed to `/ticket-pickup`).

   This prints one JSON line: `{"profile": "<standard|data-security|cross-service|architecture>", "reviewers": [...], "rationale": "<string>"}`.
   Parse it and hold `profile`, `reviewers`, and `rationale` for the rest of
   this run.

   If the subprocess exits non-zero (which includes a missing script), or
   stdout does not parse as JSON with those three keys, fail safe to the
   `architecture` profile with a rationale naming the failure (e.g.
   `classifier subprocess failed (exit <code>) — failing safe to full review`
   or `classifier produced unparseable output — failing safe to full review`),
   and continue the phase rather than aborting.

   Print:
   ```
   Review profile: <profile> — <rationale>
   ```

   Record both for the terminal summary: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" record-note --run-dir ".context/runs/$RUN_ID" --key profile --value="<profile>"` (only when `<profile>` is one of the four names above; otherwise pass it with `--value-file`),
   then, per the rule below, the same call with `--key rationale --value-file .context/runs/$RUN_ID/note-rationale.txt`.

   **`record-note` rule.** Later steps write this call as `record-note --key
   <k> ...`, meaning the full command above. Pass a fixed token or a value this
   skill computed itself (profile, `true`, a count, a closed outcome token such
   as `PASS` or `not committed`) as `--value="<v>"` (the `=` form, so a
   leading `-` is not read as an option). Any value with text from a sub-agent,
   a tool's output, or the ticket (every `warning`, the `rationale`, `committed: <path>`, any
   `skipped: <reason>` whose reason came from one) is written first with the
   Write tool to `.context/runs/$RUN_ID/note-<key>.txt`, passed as
   `--value-file` with that path, then removed with `rm -f`; a `warning` note is
   `record-note --key warning --value-file .context/runs/$RUN_ID/note-warning.txt`.
   Run calls one at a time; they are best-effort and never block or change a phase.
5.0. Deterministic plan structure lint, before any reviewer or ponytail pass.
   Run:
   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/plan_lint.py" .context/implementation-plan.md
   ```
   It prints one JSON line `{"tasks": N, "findings": [{"task": n, "rule":
   "files"|"run"|"expected"|"commit"|"numbering", "message": "..."}]}`, or
   `{"error": "..."}`. If the command exits non-zero or the output is an `error`
   (or unparseable), print `Plan lint (structure): skipped (<reason>)`, record
   nothing, and go to step 5 — best-effort, never a gate.

   If `findings` is non-empty, fix them in-session, with no sub-agent: add the
   missing files line, expected output, or commit step by re-reading
   `.context/ticket.md` and the plan, then re-run the lint. Run it at most
   three times, with fixes between runs; after the cap, continue to step 5
   without blocking. A finding that could only be cleared by inventing a
   command or commit is left unfixed, and a task that is referenced elsewhere
   is never renumbered. Hold `N` (first-run finding count) and `remaining`
   (last run's count), and print:
   ```
   Plan lint (structure): <N> finding(s), <M> fixed
   ```
   where `M = max(0, N - remaining)`. Then record `remaining`:
   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" record-plan-lint --run-dir ".context/runs/$RUN_ID" \
     --findings <remaining>
   ```
   Skip this paragraph when the lint was skipped or errored. Using the last
   lint run's findings (after the in-session fixes; unfixable findings stay
   in the count), count the tasks that have both a `files` finding and a
   `commit` finding. When that count is more than half of `tasks` and the plan
   does not contain "no tracked repo change", the plan is mostly work no
   commit can hold. Stop: skip steps 5, 6 and 7 and Phases 3 to 6, and print
   `Handoff: ticket #<ticket> is mostly work outside the repo (tasks <task
   numbers, comma-separated> have no tracked change). Do it by hand or in an
   interactive session; no PR was opened.` When run by a person, record phase2
   `failure` with the usual `update-phase` call. When run by the runner, write
   `{"stop": "<that line>"}` to the output file named in the prompt (the runner
   records the failure itself). The handoff line is not posted to the ticket,
   and no label, branch or PR changes are made. Resuming re-runs Phase 2 from
   scratch and hands off again unless the plan changed.
5. Cheap plan-level over-engineering pass, before the far more expensive
   `adversarial-plan-review` loop below.
   a. Dispatch a general-purpose subagent through the Agent tool. Its prompt
      names `.context/implementation-plan.md`, tells it to run `git diff
      --no-index -- /dev/null .context/implementation-plan.md` (exit code 1 is
      expected), invoke `ponytail:ponytail-review` on that diff, and return the
      findings verbatim. Drop `stdlib:`/`native:` findings from the result.

      The subagent's reply, including ponytail-review's closing `net: -<N>
      lines possible.` or `Lean already. Ship.` line, arrives as a tool
      result, an input to 5b/5c, not the end of the turn. Its "stop" ends the
      subagent's turn only and is **not a stopping point** for this workflow:
      continue to 5b in the same turn. Do not invoke ponytail-review in this
      session.
   b. When ponytail-review returns, continue here immediately. If it errored
      or returned nothing, treat that as no findings and add a one-line
      failure note. If no findings remain after that filtering (including the
      `Lean already. Ship.` case), set `N=0`, `M=0`, `U=0`, print
      `Plan lint: <N> finding(s), <M> applied, <U> undecided`, and go to
      step 6.
   c. Otherwise, invoke `superpowers:receiving-code-review` to evaluate each
      remaining finding against the ticket's requirements and edit
      `.context/implementation-plan.md` for ones that hold up (cut scope,
      tighten wording, drop speculative detail — "test each" means
      re-reading against the ticket, not running code). Push back on and
      discard findings that don't hold up; no rubber-stamping. No human in
      the loop here — where that skill says ask/stop for clarification,
      count the finding as `undecided` instead of blocking.

      Tally `N` (findings evaluated), `M` (applied), and `U` (undecided).
      Print `Plan lint: <N> finding(s), <M> applied, <U> undecided`.
      Runs in-session — no sub-agent dispatch, no telemetry.

      The `Plan lint:` line is mandatory on every path through step 5 and is
      what step 6 starts after; if it has not been printed, step 5 is not
      finished.
6. Invoke `adversarial-plan-review`, passing the classified `reviewers` list
   as a comma-joined `--reviewers` flag, `--allow-large` if it was passed
   to this invocation of `/ticket-pickup`, and `--skip-below 60` under the
   condition below:
   ```
   /adversarial-plan-review .context/implementation-plan.md --ticket <ticket> --reviewers <reviewers, comma-joined> [--allow-large] [--skip-below 60]
   ```
   Pass `--skip-below 60` only when `profile == "standard"` and neither
   `--full-review` nor `--no-skip-small` was passed to this invocation of
   `/ticket-pickup`. The other three profiles never pass it: that is the
   security floor, so tickets matching risk keywords are always reviewed.

   For a Jira ticket (`--source jira`), omit `--ticket` (it reads a GitHub
   issue) and always pass `--allow-large`, so the change-size gate cannot fire
   and `breakdown.py` never runs. Record the `warning` note `auto-decompose
   skipped: not supported for Jira yet; the plan review ran with --allow-large
   and without the ticket text` (the `record-note` rule).
7. Check the plan-review outcome before continuing.

   **Primary signal — what you saw.** `/adversarial-plan-review` ran in this
   session, so you read its output directly. If it printed
   `Plan review skipped: estimated <N> LOC is below --skip-below <loc>.`, the
   plan was deliberately not reviewed; record it (`record-note
   --key plan_review_skipped --value=true`, the `record-note` rule) and continue
   to Phase 3 (an absent review is not a failure here). If it printed a
   `## Change-Size Gate — decompose-required` block, resolve it automatically
   via `breakdown.py` instead of stopping (the decision is always printed
   first). `/adversarial-plan-review` wrote a fresh estimate to
   `.adversarial-plan-review/gate.json`, which `breakdown.py` reads, so
   nothing is parsed from the printed block.
   a. Decide, with no `gh` calls:
      ```bash
      python3 "${CLAUDE_PLUGIN_ROOT}/scripts/breakdown.py" --decide --gate-file .adversarial-plan-review/gate.json
      ```
      It prints `decision`, `threshold`, `estimated_loc_total` and
      `per_task_loc`. If it exits non-zero (including a missing or unreadable
      `gate.json`) or its last stdout line is not that JSON with `decision`
      `override` or `decompose`, report the split candidates from the printed
      `## Change-Size Gate` block and stop before Phase 3.
   b. Print before doing anything else (`<N>` = length of `per_task_loc`; use
      "auto-splitting into sub-issues" for `decompose`, "auto-overriding with --allow-large" for `override`):
      ```
      Change-size gate: <estimated_loc_total> LOC across <N> plan task(s) (<per-task estimated_loc, slash-joined in ascending task order>) — <auto-splitting into sub-issues|auto-overriding with --allow-large>.
      ```
   c. **`override`:** re-run, then apply this same step 7 to its output:
      ```
      /adversarial-plan-review .context/implementation-plan.md --ticket <ticket> --reviewers <reviewers, comma-joined> --allow-large
      ```
      The gate cannot fire again with `allow_large=true`. If the re-run still
      fails, stop the same way and record a failure; nothing was created.
   d. **`decompose`:** from the repo root:
      ```bash
      python3 "${CLAUDE_PLUGIN_ROOT}/scripts/breakdown.py" --gate-file .adversarial-plan-review/gate.json --plan-path .context/implementation-plan.md --repo <github_repo> --ticket <ticket> --tmp-dir ".context/runs/$RUN_ID"
      ```
      Stderr progress lines (and a traceback on `failed`) are expected. Key
      off the last stdout line's `status`, never the exit
      code: exit 1 is normal for `partial-failure` and `failed`, and (a)'s
      fallback does not apply here. If that line is not JSON with `status`
      `created`, `partial-failure` or `failed`, stop, report the raw output
      verbatim, record a failure, and add (f)'s `Reconcile the issues above`
      line, since issues may exist; do not re-run the decompose call.
      If `--epic` was passed to this `/ticket-pickup` invocation, this run is a
      node inside an `/epic-pickup` stack, which a handoff would halt: on
      `created`, report the created sub-issues, `record-note --key variant
      --value=decomposed-no-handoff` and `record-note --key sub_issue_count --value="<N>"` (digits only)
      (`<N>` = sub-issues created), run the Terminal summary (`summary.md`), and stop without a handoff.
      Without `--epic`, on `created`, `record-note --key variant --value=handed-off`
      and `record-note --key sub_issue_count --value="<N>"` (digits only), run the Terminal summary (`summary.md`) now (this run's `RUN_ID`), then print each
      created sub-issue's URL and:
      ```
      Ticket #<ticket> auto-decomposed into <N> sub-issue(s): <issue URLs, comma-separated>.
      Handing off to /epic-pickup --epic <ticket> — see its own terminal summary for the outcome.
      ```
      then invoke `/epic-pickup --epic <ticket>`. This run ends when it returns (print no second summary); its outcome is
      this run's terminal outcome; do not continue into Phase 3.
   e. **`failed`:** nothing was created; stop. On `already-decomposed`, report:
      ```
      Error: ticket #<ticket> already has sub-issues — refusing to re-invoke
      breakdown.py (re-running would create a duplicate issue set with a
      broken dependency chain). Reconcile manually.
      ```
      An `error` starting `guard-unverifiable:` counts as already decomposed,
      never as safe to create. Report it, or any other error, verbatim.
      `pickup_runner.py` counts the sub-issues before re-launching an interrupted
      Phase 2: it skips the child when the count equals the plan's task count after folding zero-LOC tasks and
      halts on any other non-zero count, so this guard is a backstop there.
   f. **`partial-failure`:** stop; no automatic retry, no epic-pickup. Report:
      ```
      Error: breakdown.py could not fully decompose ticket #<ticket>.
      Issues already created: <issue URLs, or "none" if `issues` is empty>
      <error>
      <reconciliation line — see below>
      ```
      `issues` non-empty → `Reconcile the issues above on GitHub before
      retrying; re-running as-is would duplicate them with a broken dependency
      chain.`; empty → `Nothing was created. Fix the cause named above and
      re-run.` If `<error>` names a timed-out or killed `gh issue create`, add:
      `A T<n> — ... issue may also exist on GitHub without appearing above —
      check the repo.` Record `breakdown.py partial-failure: <error>` as one
      `warning` note (the `record-note` rule).

   If it instead printed an `Error: working-tree integrity violation after
   dispatching <agent-name>.` block, **stop here** too. The plan is entirely
   unreviewed, and the working tree may still hold whatever the agent did. Do
   NOT continue to Phase 3, even though the plan file exists. Report this to
   the user, who should inspect `git log`, `git worktree list`, and `git
   branch` before deciding how to proceed. Do not attempt any cleanup yourself.

   **Secondary confirmation.** Otherwise, read the durable record:

   ```bash
   jq -r '.outcome' "adversarial-plan-review-log/$(jq -r '.run_id' .adversarial-plan-review/run.json).json"
   ```

   - `decompose-required` — reached only if the primary signal was missed.
     The per-task breakdown is not in this record; do not guess at a
     decomposition: report that the plan gated and stop before Phase 3.
   - `integrity-violation` — as above: stop, do not continue to Phase 3.
   - `revised` — the plan-reviser updated `.context/implementation-plan.md` in
     place. `no-findings` / `dry-run` / `skipped-small` — the plan was left
     unchanged (the plan-reviser does not run on those outcomes;
     `skipped-small` also ran no reviewers — `record-note
     --key plan_review_skipped --value=true` as above). Any of the four: continue
     to Phase 3.
   - no readable record (missing file, unreadable JSON, `jq` non-zero) — the
     primary signal above is authoritative. Having already confirmed neither
     the gate banner nor the integrity-violation error block was printed,
     continue to Phase 3 only if `.context/implementation-plan.md` exists,
     and record the `warning` note `plan-review outcome could not be
     confirmed from the record` (the `record-note` rule).

Record run state for this phase:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" update-phase --run-dir ".context/runs/$RUN_ID" \
  --phase phase2 --status success|failure
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" record-artifact-hash --run-dir ".context/runs/$RUN_ID" \
  --name implementation-plan.md --path .context/implementation-plan.md
```

Status is `failure` whenever the phase stopped on an error path without
reaching Phase 3: `integrity-violation`, any step 7a fall-back-to-stop
(`--decide` failed or printed an unusable result), either step 7e guard stop
(`already-decomposed` or `guard-unverifiable`), a partial-failure or failed
decompose (step 7f/7e), or a failed override re-run (step 7c). Any other
stop that does not reach Phase 3, apart from the two delegation stops named
next — including step 7d's unparseable-`breakdown.py`-output stop and the
secondary-confirmation `decompose-required` fallback above — is a `failure`
too (when in doubt, `failure`, never `success`). Record `success` only
when the phase continued into Phase 3, or on either of step 7d's deliberate
delegation stops (the decompose-and-handoff path, and the `--epic`
stop-after-created branch). Skip `record-artifact-hash` if
`.context/implementation-plan.md` does not exist (an `integrity-violation`
agent may have removed it).

**Model recommendation:** Opus produces the strongest plan. Use Sonnet when the ticket is small or well-specified and speed matters more than depth.

**Progress signal:**
```
Plan written and reviewed: .context/implementation-plan.md
```

Skipped on the step 7d decompose-and-handoff path — that path prints its own
decompose/handoff lines instead.
