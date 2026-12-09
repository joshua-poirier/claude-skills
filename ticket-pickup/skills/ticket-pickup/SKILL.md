---
name: ticket-pickup
description: End-to-end ticket pickup workflow — read GitHub ticket(s) → plan → implement → review → verify. Use with --ticket <N> [--epic <N>] [--improve-review] [--full-review] [--no-skip-small] [--allow-large] [--skip-web-check].
---

## Overview

Full-lifecycle ticket orchestrator. Reads GitHub issue(s), writes an implementation plan, lints it for over-engineering, adversarially reviews it, archives it to the ticket, implements via subagent-driven development, runs adversarial + loop review, and verifies acceptance criteria. All ephemeral artifacts live under `.context/`.

**Depends on:** `superpowers` plugin (writing-plans, subagent-driven-development, finishing-a-development-branch, requesting-code-review, receiving-code-review), `adversarial-plan-review` plugin, `adversarial-review` plugin, `ponytail` plugin (ponytail-review).

**Run variables:** `ticket`, `epic`, `github_repo`, `pr_base`, `RUN_ID`, and the flags passed this run (`--improve-review`, `--full-review`, `--no-skip-small`, `--allow-large`, `--skip-web-check`). Step 3's `init` stores all of them in `.context/runs/$RUN_ID/run.json` (`RUN_ID` is that directory's name); a later phase re-reads them from there when they are no longer in context.

---

## Step 1 — Parse arguments

| Argument | Type | Effect |
|----------|------|--------|
| `--ticket <N>` | required | GitHub issue number for the task ticket |
| `--epic <N>` | optional | GitHub issue number for the parent epic |
| `--improve-review` | optional flag | After review, improve **all** aspects of the review orchestration — file GitHub issues for reproducible coverage gaps in both `/adversarial-review` (from PR comments) and `/adversarial-plan-review` (from plan deviations, plan-attributable PR findings, and verdict patterns) |
| `--full-review` | optional flag | Force the full five-reviewer profile (`architecture`) in Phase 2's plan review, bypassing ticket-based classification |
| `--no-skip-small` | optional flag | Never pass `--skip-below` to `/adversarial-plan-review` in Phase 2, so a small standard-profile plan still gets the full plan review |
| `--allow-large` | optional flag | Passed through to `/adversarial-plan-review` in Phase 2 as `--allow-large`, bypassing its Step 6 change-size gate for this run |
| `--base <ref>` | optional | Base ref for review/self-improvement diffs and the eventual PR — default `origin/main`. Set by `/epic-pickup` to the previous node's branch when stacking; unattended runs should pass this explicitly to pre-answer `finishing-a-development-branch`'s interactive base-confirmation prompt (Phase 3) rather than leaving it to guess `main`/`master` via `git merge-base`. |
| `--skip-web-check` | optional flag | Skip Phase 6's `/web-check` step even when the repo has the skill and the diff touches UI code |

If `--ticket` is not provided, prompt interactively:

```
No ticket number provided. Enter the GitHub issue number for the task ticket:
```

Accept only a positive integer. On invalid input, fail with:

```
Error: ticket number must be a positive integer (e.g. --ticket 697).
```

Hold the resolved value — `<ref>` if `--base` was passed, `origin/main` otherwise — as `<pr_base>` for the rest of this run. If `--base` was passed, validate it BEFORE running any command with it: reject any value that does not match `^[A-Za-z0-9_][A-Za-z0-9._/-]*$` (no leading `-`, `.`, or `/`). Do this allowlist check first, since the verification command is itself a shell command built from `<ref>`. Only once `<ref>` passes the allowlist, verify it resolves via `git rev-parse --verify "<ref>" --` (always double-quoted, with `--` AFTER `<ref>`; before it, rev-parse treats `<ref>` as a pathspec and always fails); abort the run with a clear error before Phase 2 begins if either check fails.

**Quoting requirement — applies everywhere `<pr_base>` is used below.** `<pr_base>` (and any substring derived from it) is always double-quoted when embedded in an actual shell/git command, e.g. `git diff "<pr_base>"...HEAD` — never interpolated bare. This applies at every one of the sites below, including inside a dispatched sub-agent prompt's own command text: sub-agents do not inherit this session variable, so before sending each dispatch prompt in Phase 6, substitute the literal resolved value for `<pr_base>` into its text with the same double-quoting applied to the substituted value. Every review/self-improvement diff command in Phase 3 (`${CLAUDE_SKILL_DIR}/phases/phase-3.md`) and Phase 6 (`${CLAUDE_SKILL_DIR}/phases/phase-6.md` and `phase-6b.md`) uses `<pr_base>` instead of a hardcoded `origin/main`.

---

## Step 2 — Infer GitHub repository

```bash
git remote get-url origin
```

Parse the output to extract `owner/repo`. Handle all common remote formats:
- HTTPS: `https://github.com/<owner>/<repo>[.git][/]` → `<owner>/<repo>`
- SSH (scp-like): `git@github.com:<owner>/<repo>[.git][/]` → `<owner>/<repo>`
- SSH (URL): `ssh://git@github.com/<owner>/<repo>[.git][/]` → `<owner>/<repo>`

Normalise by stripping any trailing `.git` and trailing `/`. Prefer `gh repo view --json nameWithOwner -q .nameWithOwner` when available, falling back to the manual parse above. Store as `github_repo`. On failure or unparseable output, abort:

```
Error: could not infer GitHub repository from git remote.
Ensure origin is set to a GitHub remote, then retry.
```

---

## Step 3 — Initialise .context/ and run state

```bash
mkdir -p .context
grep -q '.context/' .gitignore 2>/dev/null || echo '.context/' >> .gitignore
```

Helper scripts are invoked as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/<name>.py"`. Claude Code replaces `${CLAUDE_PLUGIN_ROOT}` with this plugin's install directory in the skill text before you read it, including inside sub-agent prompts in this file (phase files are not substituted: see the Phase-file loop), so pass commands through as written; it is not a Bash environment variable. A missing script makes `python3` exit 2, so each call's "exits non-zero or prints unparseable output" fallback also covers a corrupted install. Every mutating `run_state.py`/`telemetry.py` subcommand (all but `find-resumable`, `summarize`, and `tokens`) always exits 0; when one prints `"status": "warning"` or `python3` exits non-zero, relay it as a warning and continue: run-state tracking and telemetry never block or fail a phase.

Compute the base SHA once, before any implementation work begins:

```bash
BASE_SHA="$(git rev-parse HEAD)"
```

Check for a resumable prior run before creating a new one:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" find-resumable --context-dir .context --ticket <ticket> --base-sha "$BASE_SHA"
```

- If the result has `"resumable": true`: a previous run for this ticket
  did not complete Phase 5 (loop review) and its `ticket.md` /
  `implementation-plan.md` still match what that run recorded, and `git HEAD`
  hasn't moved since. Because HEAD is compared, a run started from another
  branch starts fresh; check out the feature branch first to resume. (`epic`
  is not matched; it is metadata only.) Reuse that run: set `RUN_ID` to the
  basename of its `run_dir` field, skip Phases 1–4 entirely, and resume
  directly at **Phase 5**. Print:
  ```
  Resuming run <RUN_ID> for ticket #<ticket> — Phase 5 (loop review) previously did not complete.
  ```
  Then record this invocation's values, one `--flag <name>` per flag passed this run (name without its leading `--`):
  ```bash
  python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" resume --run-dir ".context/runs/$RUN_ID" --pr-base "<pr_base>"
  ```
  It starts a new attempt (warnings recorded earlier print as `(earlier attempt)` in the summary) and overwrites the stored `pr_base` and flags with this invocation's. If the JSON's `report` is non-null, print it verbatim; the new values are the ones to use from here on.
  Re-entering the loop is safe because `auto_commit.py` no-ops when nothing
  is staged.
- If `"resumable": false` (no prior aborted run, or `find-resumable` itself
  exited non-zero or printed unparseable output): proceed as a fresh run —
  compute `RUN_ID` and create the run directory, then initialise `run.json`:

```bash
TICKET_ID_SAFE="<ticket>"
case "$TICKET_ID_SAFE" in
  *[!A-Za-z0-9_-]*) TICKET_ID_SAFE="unknown" ;;
esac
RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)-ticket-${TICKET_ID_SAFE}-$$"
mkdir -p ".context/runs/$RUN_ID"
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" init --run-dir ".context/runs/$RUN_ID" \
  --source ticket-pickup --ticket <ticket> \
  $( [ -n "<epic>" ] && printf -- '--epic %s' "<epic>" ) \
  --base-sha "$BASE_SHA" --github-repo <github_repo> --pr-base "<pr_base>"
```

Append one `--flag <name>` per flag passed this run, the name without its leading `--` (e.g. `--flag allow-large`).

When `--epic` was not passed this run, substitute `<epic>` as the empty string (never the literal placeholder text) so `[ -n "<epic>" ]` evaluates false and the `--epic` segment is omitted; `init`'s `--epic` is an `int`, so the literal text `<epic>` makes `init` warn and write no `run.json`.

`RUN_ID` and `.context/runs/$RUN_ID` (the **run directory**) are referenced by every telemetry call in Step 4, every run-state call below, and the phases that follow. The ticket value is restricted to `[A-Za-z0-9_-]` before being interpolated into a filesystem path (falls back to the literal string `unknown` otherwise) to prevent path traversal, and the shell PID (`$$`) is appended so two runs starting within the same UTC second never collide. `RUN_ID` is computed once in Step 3 and held in your own context, not a persisted shell variable — substitute its literal value into every later command that references it. One writer per ticket: concurrent `/ticket-pickup` invocations for the same ticket are unsupported.

---

## Step 4 — Telemetry pattern

Every sub-agent dispatch in Phases 4, 5, and 6 is recorded; Phase 1's ticket read and Phase 3's archive step are mechanical `gh` calls and record nothing.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/telemetry.py" start --run-dir ".context/runs/$RUN_ID" \
  --phase <phase-name> --purpose <purpose> --model <model-tier> --prompt-bytes <n>
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/telemetry.py" end --run-dir ".context/runs/$RUN_ID" \
  --purpose <purpose> --status success|failure --output-bytes <n>
```

Run `start` just before the dispatch and `end` when it returns; for a backgrounded dispatch, run `end` when its completion is observed. Run `end` even after `start` printed a warning (it then writes an untimed `unknown` record), relaying the warning. A timed-out dispatch records `failure` (`timeout` is unused). Never pass prompt or output text as an argument, only byte counts, piped straight into `wc -c` (e.g. `PROMPT_BYTES=$(printf '%s' "$PROMPT" | wc -c)`), never via a scratch file. On any abort path, record `end --status failure` before the phase halts. Telemetry never blocks or fails a phase.

---

## Phase-file loop

Every phase lives in `${CLAUDE_SKILL_DIR}/phases/`: `phase-1.md`, `phase-2.md`, `phase-3.md`, `phase-4.md`, `phase-5.md`, `phase-6.md` (which continues in `phase-6b.md`; Phase 6 is not done until both are followed, so Read both files at the start of Phase 6, before its first dispatch), and `summary.md` for the Terminal summary. At the start of each phase, Read its file and follow it, even if you read it earlier in this session.

Phase files are read as-is, without this file's substitution: in their commands, in sub-agent prompts you dispatch from them (substitute before sending) and in prompt input values, replace each `{CLAUDE_PLUGIN_ROOT}` placeholder (with its leading `$`) with `${CLAUDE_PLUGIN_ROOT}` and each `{CLAUDE_SKILL_DIR}` placeholder (with its leading `$`) with `${CLAUDE_SKILL_DIR}`, before applying any phase instruction to change nothing else in a command. A command that still contains the literal `{CLAUDE_PLUGIN_ROOT}` is wrong: replace it before running. When a step cites a rule in another phase (e.g. Phase 2 step 4's `record-note` rule), Read that phase file.

If you are unsure which phase is next (for example after a context compaction), run:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" current-phase --run-dir ".context/runs/$RUN_ID"
```

and continue from its `next` (`summary` means read `summary.md`). If `phase_state` already shows `failure` for `next` (only possible for `phase1` or `phase2`: Phase 4 records only `success` in `phase_state`, and phases 3, 5 and 6 count as done after `failure`), the run stopped there on purpose: report it and stop; do not re-run it. Phases 3 and 6 are recorded only when they end, so `next` can name a phase that was cut off mid-way: re-Read its file, but skip each step whose effect already exists (the plan comment on the ticket, commits on the branch, an open PR per `gh pr view`, issues already filed) instead of repeating it. If that phase had already aborted (e.g. Phase 3's merge-base or empty-diff check), report it and stop. Re-read the run variables from `.context/runs/$RUN_ID/run.json`. Values a phase held only in context (Phase 2's `profile`/`reviewers`, Phase 3's `undeclared` list) are not saved: after a compaction re-Read the current phase file, re-run its classification step if `profile` is needed, and treat `undeclared` as unavailable. If `RUN_ID` itself is lost, it is the newest `.context/runs/*-ticket-<ticket>-*` directory (names start with a timestamp); if none exists, stop and report.
