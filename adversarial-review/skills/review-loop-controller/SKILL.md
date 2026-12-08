---
name: review-loop-controller
description: Use when the adversarial-review entry-point hands off control after run initialisation to begin the multi-round review loop.
---

## Overview

Orchestrates the full adversarial review loop: context building, parallel reviewer dispatch, meta-critic curation, ledger reconciliation, implementer invocation, convergence checking, and optional GitHub publish. Owns all logic after `adversarial-review` completes init.

## Phase map

1. Pre-flight, then each round: Phase A, Reviewer Dispatch, Meta-critic, Phase B.
2. Dry-run exit (dry-run only): `controller-terminal.md`.
3. Implementer, then Phase C; C4 is in `controller-phase-c4.md`.
4. Phase D (apply only): `controller-phase-d.md`.
5. Convergence / cap check; its verification gate is in `controller-verification-gate.md`.
6. Terminal summary, GitHub publishing, Emit run metrics: `controller-terminal.md`.

Reference files live in `<skill_base_dir>/../../references/`. If this skill text ends before `## Emit run metrics`, Read `<skill_base_dir>/SKILL.md` in full before continuing.

## Pre-flight

After the `adversarial-review` entry-point initialises `.adversarial-review/`, this skill takes over:

1. Read `.adversarial-review/run.json` — extract `base_ref`, `mode`, `run_id`, `publish_summary`, `current_round`, `max_rounds` (if present), `reviewers` (JSON array of requested reviewer names, or null if not set), `head_sha` (the branch HEAD at init), `strict_head` (boolean, defaults to `false` if absent for backward compatibility), and `post_implementation_review` (boolean; defaults to `true` if absent for backward compatibility with runs started by an older entry-point that does not stamp it). Also initialise `head_drifted = false` — a session-local flag set to `true` if drift is detected at any point during the run.
2. Resolve the script path the same way as other script calls in this
   controller: `<skill_base_dir>/../../scripts/parse_config.py`. Use the Read tool
   to confirm the file exists before calling it — if missing, this is a
   corrupted install; stop with:

   ```
   adversarial-review/scripts/parse_config.py not found.
   This script is required to read .adversarial-review.yaml. See adversarial-review/scripts/README.md for setup.
   ```

   Then run it — it prints the full resolved config as JSON on stdout.
   Replace `<skill_base_dir>` with the "Base directory for this skill" path
   from your runtime context header, the same substitution the other script
   calls in this document use:

   ```bash
   repo_root=$(git rev-parse --show-toplevel) || exit 1
   config=$(python3 "<skill_base_dir>/../../scripts/parse_config.py" "$repo_root")
   ```

   If this command exits non-zero, prints nothing, **or `repo_root` came back
   empty**, abort the run and report
   `Error: parse_config subprocess failed: <error>`. Do NOT fall back to
   hand-reading the YAML or to assumed defaults — a config the operator did
   set would then be silently discarded, which is the exact drift this script
   exists to prevent. An empty `repo_root` needs its own check because the
   script would then resolve `.adversarial-review.yaml` against the process's
   cwd, print a full set of defaults, and exit `0`.

   Parse the JSON and keep it in scope for the rest of this skill as `config`.
   Bind the bare names used throughout the rest of this document from it:
   `min_severity = config["min_severity"]` (the severity floor) and
   `force_round_min_new_lines = config["force_round_min_new_lines"]` (the line
   threshold for the post-Phase-D new-code gate in Convergence / cap check; a
   value of `0` disables the gate). For `max_rounds`, `run.json`'s value (if
   present) takes precedence over `config["max_rounds"]` — `run.json` is the
   canonical per-run state, already resolved once at init time including any
   CLI `--max-rounds` override — so bind `max_rounds` from `run.json` when
   present and from `config["max_rounds"]` otherwise.

   If `config["config_warnings"]` is a non-empty list, print each entry before
   continuing — each names a config key the operator set to an invalid value
   (or the config file itself as unreadable), which the script has silently
   replaced with a built-in default. This is the single warning channel: the
   `force_round_min_new_lines` warning arrives here too, not in a field of its
   own.
3. Severity ordering: `critical > high > medium > low > info`.
4. Initialise `ledger = []` and reviewer states: generalist=`eligible`, security=`eligible`, architecture=`eligible` (`scope_genuinely_matched=false`), iac=`eligible`, iac_ci=`eligible`. The `scope_genuinely_matched` flag is architecture-only and additive — it lives alongside the architecture reviewer's status label (every existing operation that reads or sets a reviewer's status label is unchanged; "mark architecture `blocked`" still sets the *status*). It is (re)set on each architecture main-round dispatch (see "Record the genuine-scope-match flag") and consulted only at Terminal-summary classification. Also initialise `forced_rounds = []` — a session-local list of `{round: N, lines: M}` entries; populated by the new-code gate in Convergence / cap check; reported in the terminal summary.

   Also initialise `agent_dispatches = 0` — a session-local integer incremented
   by 1 immediately before every Agent-tool dispatch this controller makes
   (each main-round reviewer, the main-round meta-critic, the implementer
   invocation, the post-apply generalist, each Phase D reviewer, the Phase D
   meta-critic). It is written to the run-metrics record at terminal summary.

   Also initialise `post_impl_review_runs = []` — a session-local list of
   `{round: N, ran: bool, findings: M, skip_reason?: string}` entries. Append one
   entry per round in Phase C4 (see Phase C4): `ran=false, findings=0` with
   `skip_reason: "gated-off"` when the pass is gated off
   (`post_implementation_review == false`); `ran=false, findings=0` with
   `skip_reason: "no-implementer-changes"` when the implementer made no changes;
   `ran=true, findings=M` (no `skip_reason`) when the pass ran, where `M` is the
   count of NEW issues it added to the ledger this round. Reported in the terminal
   summary and the run-metrics record.

   Also initialise `_verification_block_counts = {}` — a session-local dict
   mapping `cmd_signature → int` (where `cmd_signature` is `kind + "|" + cmd`,
   set by the verification gate's finding builder (see `references/controller-verification-gate.md`)). It tracks how many
   consecutive convergence attempts a given verification command has blocked,
   and is reset to `0` for a command whenever that command passes. Used by the
   verification gate's early-STOP logic (see Convergence / cap check) and by the
   terminal summary. The verification gate is always active in apply mode (no
   `verify_before_converge` flag — disable by not running in apply mode) and uses
   a hard-coded 600s-per-command timeout (no `verify_timeout` config key). Also
   initialise `verification_runs = []` — a session-local list of
   `{round: N, results: [...]}` entries appended each round the gate runs, used
   only to render the terminal summary's per-command no-silent-skip report (not
   written to run-metrics).
5. Use `config["models"]` (from the Step 2 `parse_config` call — already
   deep-merged with built-in defaults per-key, so a partially-specified
   `models` block never replaces the whole thing). The built-in defaults are
   `generalist.round_1` = `haiku`, `generalist.default` = `sonnet`,
   `security` = `sonnet`, `architecture` = `sonnet`, `iac` = `sonnet`,
   `iac_ci` = `sonnet`, and `meta_critic` = `sonnet`.

   For reviewer and meta-critic dispatch, use `parse_config.py`'s
   `resolve_model(config["models"], reviewer, round)` — do not reimplement the
   `generalist.round_1` vs `generalist.default` branching here. It is a plain
   lookup on the already-parsed JSON, so no subprocess is needed: for
   `generalist`, `round == 1` selects `models.generalist.round_1` and any later
   round selects `models.generalist.default`; every other reviewer selects
   `models[reviewer]` regardless of round (an unrecognised reviewer name falls
   back to `sonnet` rather than erroring).

---

## Progress signals

Emit lightweight progress signals so the user can distinguish a running review from a frozen or finished one. These are presentation-only — they never change review, ledger, or convergence logic.

**Session-local state:** maintain `round_tasks` — a map from phase slug to the task `id` returned by `TaskCreate`. Reset it at the start of every round.

**Phase-task set per round** (created at the top of each round — see Phase A):

| slug | subject (substitute `<N>`) | activeForm | created in |
|---|---|---|---|
| `context` | `Round <N> — Context & eligibility` | `Building diff context` | every round |
| `reviewers` | `Round <N> — Reviewers` | `Running reviewers` | every round |
| `metacritic` | `Round <N> — Meta-critic & ledger` | `Curating findings` | every round |
| `implementer` | `Round <N> — Implementer & verdicts` | `Applying fixes` | apply mode only |
| `postapply` | `Round <N> — Post-apply & convergence` | `Checking convergence` | apply mode only |

In **dry-run mode** create only the first three tasks (the implementer and post-apply phases never run). Dry-run only ever runs round 1.

**Phase transitions** — at each boundary, `TaskUpdate` the finishing task to `completed` and the next to `in_progress`:

| Boundary | completed → | in_progress → |
|---|---|---|
| Reviewer Dispatch begins | `context` | `reviewers` |
| Meta-critic dispatch begins | `reviewers` | `metacritic` |
| Implementer phase begins (apply mode) | `metacritic` | `implementer` |
| Phase C4 begins (apply mode) | `implementer` | `postapply` |
| Convergence/cap decision made | `postapply` | — |

**Exit handling:**
- Dry-run exit: mark `metacritic` `completed`, then stop.
- Empty-diff exit (Step A2): mark `context` `completed`; additionally, mark all other `round_tasks` entries (still pending, not yet `in_progress`) as `completed` to clear orphaned task entries from the UI, then stop.
- No-eligible-reviewers exit (Step A4): leave `context` `in_progress`; additionally, mark all other `round_tasks` entries (still pending, not yet `in_progress`) as `completed` to clear orphaned task entries from the UI, then stop.
- Strict-head abort (Step A0): leave `context` `in_progress`; additionally, mark all other `round_tasks` entries (not yet `in_progress`) as `completed` to clear orphaned task entries from the UI.
- Other aborts (malformed meta-critic, missing verdicts, unregistered agent type): leave the current `in_progress` task unchanged so the list shows where the run stopped; do not complete or delete remaining tasks.

**Terminal emit-lines** (printed to the terminal as ordinary output, in addition to the task markers):
1. **Round banner** — top of every round's Phase A: `Round <N> / up to <max_rounds> — building diff context…`
2. **Reviewer dispatch** — immediately before every `run_in_background=true` parallel fan-out (main-round Reviewer Dispatch and Phase D's D4): `Dispatching <count> reviewer(s) in parallel: <comma-separated names>. Waiting for results…` (`<count>` is the number of reviewers in this fan-out, not the round number).
3. **Implementer/post-apply markers** (apply mode): `Round <N> — implementer applying fixes…` at the start of the Implementer phase, and `Round <N> — post-apply pass complete.` after the convergence/cap decision is made.

If `TaskCreate`/`TaskUpdate` are unavailable in the running harness, skip the task-marker steps silently — the emit-lines alone still convey progress.

---

## Round N — Phase A: Context and eligibility

**Step A-pre: Progress signals (see "## Progress signals").** Reset `round_tasks`. Emit the round banner:
```
Round <N> / up to <max_rounds> — building diff context…
```
Then create this round's phase tasks (5 in apply mode, 3 in dry-run mode) via `TaskCreate`, recording each returned `id` into `round_tasks`, and `TaskUpdate` the `context` task to `in_progress`.

(`<max_rounds>` was resolved in Pre-flight step 2; `<N>` is the current round.)

**Step A0: HEAD drift check** — Before any other Phase A work, compare the current branch HEAD to `head_sha` (already extracted from `run.json` at Pre-flight). If `head_sha` is absent or `null` (backward compatibility with runs started by an older entry-point that does not stamp `head_sha`), skip the drift check and proceed to Step A1.

Otherwise, run:

```bash
current=$(git rev-parse HEAD)
```

If `current != head_sha`:
- Set `head_drifted = true`.
- Emit this structured warning to the terminal:
  ```
  Warning: branch HEAD has advanced since this review was initialised.
    Review HEAD : <head_sha>
    Current HEAD: <current>
  The review may be operating on stale state. Re-run /adversarial-review to review the current branch.
  ```
- If `strict_head` is `true`: abort the run immediately with exit code 1. Do not proceed to Phase A1 or any subsequent phase. Leave any `in_progress` `round_tasks` entry unchanged before aborting (see "## Progress signals" — Exit handling, "Strict-head abort").
- If `strict_head` is `false`: emit the warning and continue to Step A1 normally.

**Step A1:** Invoke the `context-builder` skill. It returns the summary line; the payload is at `context_path` (relative to the repo root). Main-round inputs are built by script; only Phase D and the verification gate Read individual fields from `context_path`. The context holds `diff_payload`, `architecture_docs`, `architecture_scope_map`, `security_path_globs`, `iac_detected`, `iac_prompt_modified`, `iac_ci_detected`, `prompt_modified_reviewers`, `prompt_defense_missing`. The following optional enrichment fields may also be present:
- `acceptance_criteria` — a list of strings nested **inside** `diff_payload` (i.e., `diff_payload["acceptance_criteria"]`), populated from a linked issue if one was found.
- `changelog_inconsistencies` — a list of strings at the **top level** of the context-builder output (alongside `diff_payload`, `architecture_docs`, etc.), populated by Step 6b changelog checks.
- `pr_context` — an object at the **top level** of the context-builder output (alongside `diff_payload`), present only when an open PR exists for the current branch (issue #79). It carries `number`, `title`, and `body`. Treat it as absent when not present. It is consumed **only** by the generalist reviewer.
- `referenced_skill_docs` — an array of `{path, content}` objects (optionally carrying `content_integrity`) at the **top level** of the context-builder output (alongside `diff_payload`, `architecture_docs`), present only when a changed `SKILL.md` backtick-references another skill not already in the diff (issue #157). Treat it as absent when not present. It is consumed **only** by the generalist reviewer.
- `ci_status` — an array of `{name, state, link, description}` objects at the **top level** of the context-builder output (alongside `diff_payload`, `pr_context`), present only when an open PR exists for the current branch and CI check status could be determined via `gh`. Treat it as absent when not present. It is consumed **only** by the generalist reviewer.
- `repo_conventions` — an object (`{path, content, truncated}`) at the **top level** of the context-builder output (alongside `diff_payload`, `pr_context`), present only when a listed convention doc (`conventions.docs`, default `CLAUDE.md`) was found; `path` is a list. Treat it as absent when not present. It is consumed by the generalist and security reviewers.
- `reference_files` — an array of `{new_file, siblings, truncated}` objects nested **inside** `diff_payload` (i.e., `diff_payload["reference_files"]`), present only when context-builder's Step 9k found sibling files for a newly added file. Treat it as absent when not present. It is consumed **only** by the generalist reviewer.
- `removed_symbol_callers` — an array of `{symbol, removed_from, callers, truncated}` objects nested **inside** `diff_payload` (i.e., `diff_payload["removed_symbol_callers"]`), present only when context-builder's Step 9l found remaining callers of a removed symbol. Treat it as absent when not present. It is consumed **only** by the generalist reviewer.

These fields are optional — treat them as absent when not present.

**Step A2:** If context-builder stopped or `status` is not `ok`, stop the run; do not start another round. On `status == "empty"` context-builder has already printed the FM-2 message (`Nothing to review — diff against '<base_ref>' is empty.`, see `references/failure-modes.md`), so exit cleanly without printing it again. On `status == "ok"` with `files == 0` (a binary- or mode-only diff the parser drops), print that FM-2 message and take the same clean exit. Before either exit, mark the `round_tasks['context']` task `completed` and mark all other pre-created phase tasks (still pending) `completed` to clear orphaned entries (see "## Progress signals" — empty-diff exit). On any other non-ok status, leave the tasks as "Other aborts" specifies.

**Step A3:** Apply skip rules:
- `architecture_docs` empty AND `"architecture" not in prompt_modified_reviewers` → mark architecture `skipped` (reason: `no-architecture-docs`)
- `architecture_docs` non-empty but `architecture_scope_map` empty AND `"architecture" not in prompt_modified_reviewers` → mark architecture `skipped` (reason: `no-derivable-scope-map`)
- `iac_detected` is `false` AND `iac_prompt_modified` is `false` → mark iac `skipped` (reason: `no-iac-files`)
- `iac_ci_detected` is `false` AND `"iac_ci" not in prompt_modified_reviewers` → mark iac_ci `skipped` (reason: `no-iac-ci-files`)
- `reviewers` in `run.json` is non-null and a reviewer's name is not in that list → mark it `skipped` (reason: `excluded-by-reviewers-flag`). When `reviewers` is null, no reviewer is excluded by this rule.

(`generalist` and `security` are never skip-gated by `prompt_modified_reviewers` — they already run unconditionally every round, so their own prompt-content self-check needs no skip-rule interaction; see Task 5/Task 6's "Note on trigger mechanism".)

When `iac_prompt_modified` is `true` and iac is NOT skipped, append `(iac: prompt-content mode)` to the Reviewer Dispatch progress line (`Dispatching <count> reviewer(s)...`, see "## Round N — Reviewer Dispatch (parallel)") so later debugging can distinguish this dispatch from a normal Terraform-triggered one.

Likewise, when `prompt_modified_reviewers` is non-empty, append `(prompt-content: <comma-separated names>)`, and when `prompt_defense_missing` is non-empty, append `(defense missing: <comma-separated names>)` to the same line. The per-round context file is not a run log, so without these suffixes a run leaves no record of whether the prompt-content gate fired — and the gate's whole purpose is to keep a reviewer dispatched that the ordinary skip rules would have dropped, which is otherwise indistinguishable in the run log from the gate silently not firing at all.

**Step A4:** If no eligible reviewers remain — fail per FM-5 of `references/failure-modes.md`:

```
No eligible reviewers. Check that at least one reviewer is not excluded by --reviewers and that architecture docs exist if architecture reviewer is the only one requested.
```

Leave the `round_tasks['context']` task `in_progress`, and mark all other pre-created phase tasks (still pending) `completed` to clear orphaned entries, before stopping (see "## Progress signals" — no-eligible-reviewers exit).

---

## Round N — Reviewer Dispatch (parallel)

**Progress (see "## Progress signals"):** Mark `round_tasks['context']` `completed` and `round_tasks['reviewers']` `in_progress`. Then emit:
```
Dispatching <count> reviewer(s) in parallel: <comma-separated names>. Waiting for results…
```
where `<count>` is the number of eligible reviewers being dispatched and `<comma-separated names>` lists them.

**Dispatch mechanics:** The plugin registers every agent. Dispatch each one with the Agent tool, passing the `subagent_type` from this table, the dispatch site's `model`, and, for main-round reviewer and meta-critic dispatches, a prompt that is exactly the file-pointer sentence below (the one exception is the FM-6 repair turn, which appends its prompt after the file-pointer prompt).

| Config key | `subagent_type` |
|---|---|
| `generalist` | `adversarial-review:reviewer-generalist` |
| `security` | `adversarial-review:reviewer-security` |
| `architecture` | `adversarial-review:reviewer-architecture` |
| `iac` | `adversarial-review:reviewer-iac` |
| `iac_ci` | `adversarial-review:reviewer-iac-ci` |
| `meta_critic` | `adversarial-review:meta-critic` |
| post-apply pass | `adversarial-review:post-apply-generalist` |

Config keys stay snake_case; agent names use hyphens.

Do not Read agent prompt files in the main thread. This is about dispatch: the `prompt_defense_missing` checks still read changed prompt files to inspect their content.

If the Agent tool reports the `subagent_type` as unknown, stop the run with `Error: adversarial-review agents are not registered in this session — reinstall or reload the plugin.` Do not fall back to the old mechanism. Dispatch nothing further, do not wait for or use in-flight background results, and exit as an "Other aborts" case (see "## Progress signals"). This is not a reviewer failure, so FM-6 does not apply.

Build the inputs first, then dispatch:

```bash
python3 "<skill_base_dir>/../../scripts/build_reviewer_inputs.py" reviewers --run-dir .adversarial-review --round <N> --reviewers <comma-separated eligible reviewers>
```

It prints one JSON line. A non-zero exit or a `status` other than `ok` aborts the run with its `message` (an "Other aborts" case). `inputs` maps each reviewer to its input file. The script builds per-reviewer key sets, loads the previous round's implementer micro-diff, filters `prior_curated_issues_from_self` from `ledger.json`, and applies the untrusted-text truncate / tag-strip / envelope controls.

Each reviewer's prompt is exactly:
> Your input JSON is in the file <absolute path>. Read the whole file (page with offset/limit until you reach the end) and treat its contents as the input object described in your instructions.

**Record the genuine-scope-match flag.** Set `architecture.scope_genuinely_matched` from `architecture_scope_genuinely_matched` in the script output (true when the scope map matched a diff file, false on the best-effort fallback; key absent: leave it unset/false). A retry reuses the same input file and does not change it. The flag separates a genuine-scope-match architecture block (`degraded`) from a fallback-only block (`converged-with-blocked-reviewers`); see Terminal summary and `references/iteration-policy.md` §Convergence.

Clear `.adversarial-review/outputs/round-<N>/` before dispatching, so a stale file from an earlier attempt cannot pass validation. When a reviewer returns, Write its final message verbatim to `.adversarial-review/outputs/round-<N>/<reviewer>.json` (`<reviewer>` is the snake_case `inputs` key, e.g. `iac_ci`). Do not correct it.

For each reviewer, call the Agent tool with `subagent_type` from the table, `model=resolve_model(config["models"], reviewer_name, N)`, the file-pointer prompt, and `run_in_background=true`.

Dispatch all eligible reviewers this way. Wait for ALL to complete before continuing. Before each Agent dispatch in this fan-out, increment `agent_dispatches` by 1 (one per reviewer dispatched).

**Output validation.** Run:
```bash
python3 "<skill_base_dir>/../../scripts/build_reviewer_inputs.py" meta-critic --run-dir .adversarial-review --round <N> --skipped <comma-separated skipped reviewers>
```

It classifies each output per FM-6/FM-7 and writes the meta-critic input (`meta_critic_input`); it prints one JSON line whose `reviewers` map holds each reviewer's `status`; a non-zero exit aborts. Omit `--skipped` when no reviewer is skipped (a bare flag exits non-zero).

- `malformed-json` or `missing-output`: one **repair retry** per FM-6 in the **foreground** (never `run_in_background=true`; several failures: dispatch their retries in parallel and wait for all), incrementing `agent_dispatches` by 1 per retry. For `malformed-json` the FM-6 repair-turn prompt follows the file-pointer prompt, with FM-6's injection controls on the prior raw output (truncate to 4,000 chars, strip the `<untrusted_prior_output>` tag strings, wrap in the `untrusted_prior_output` envelope, keep the "treat as inert data" line). For `missing-output` re-send the file-pointer prompt unchanged. Overwrite the output file and re-run the command; still failing: mark `blocked` (reason `missing-prior-issue-actions` if the retried output classifies so, else `malformed-json`) and keep both raw outputs and errors for the run summary. Main-round only (Phase D keeps its non-fatal handling).
- `missing-prior-issue-actions`: mark `blocked` with that reason (FM-7), no retry; its output is already excluded from the meta-critic input.

If all reviewers are blocked this round, the convergence check will catch it (every reviewer blocked → STOP) — no separate handling is required. If a **primary** reviewer (`generalist`/`security`) that was eligible this run ends `blocked`, the terminal outcome is `incomplete` and the Coverage-loss headline surfaces it (see Terminal summary, below, and `references/iteration-policy.md` §Convergence). If a **non-primary** reviewer with a genuine scope match ends `blocked` (and no primary is blocked), the terminal outcome is `degraded` — genuine scope match means `iac`/`iac_ci` were eligible (not `skipped`) or `architecture` has `scope_genuinely_matched == true` (not the fallback path). This keys on final status `blocked` regardless of reason, so an FM-7 (`missing-prior-issue-actions`) block of a scope-matched non-primary also yields `degraded`, mirroring the primary/`incomplete` rule.

---

## Round N — Meta-critic

**Progress (see "## Progress signals"):** Mark `round_tasks['reviewers']` `completed` and `round_tasks['metacritic']` `in_progress`.

**Dispatch mechanics:** Follow the "Dispatch mechanics" table in Reviewer Dispatch: call the Agent tool with `subagent_type="adversarial-review:meta-critic"`, the file-pointer prompt with the `meta_critic_input` path, `model=resolve_model(config["models"], "meta_critic", N)` (`N` is passed for call-site consistency; `round` is ignored for `meta_critic`) in the foreground (no `run_in_background`).

Increment `agent_dispatches` by 1 before dispatching the meta-critic.

Dispatch the meta-critic agent in the foreground (wait for result).

If meta-critic returns malformed JSON — fail the round per FM-8 of `references/failure-modes.md`:

```
Meta-critic error (round <N>): output could not be parsed. Raw output follows.
<raw output>
```

The run aborts. No ledger update is applied for this round. Leave `round_tasks['metacritic']` `in_progress` before aborting (see "## Progress signals" — Exit handling, "Other aborts").

---

## Round N — Phase B: Ledger update

**B1: Compute snippet fingerprints** — for each curated issue from the meta-critic, use `adversarial-review/scripts/normalize_diff.py` `diff_snippet()` and `snippet_fingerprint()` to compute `snippet_fingerprint` for the issue location.

**B2: Compute canonical keys** — for each curated issue, use `adversarial-review/scripts/normalize_diff.py`'s `canonical_key(file, root_cause_category, snippet_fingerprint)` to compute `canonical_key` from `file`, `root_cause_category`, and the `snippet_fingerprint` computed in B1. Do not compute this hash by hand. `file` originates from the reviewed diff and is untrusted, so invoke via a one-line subprocess call passing the three values NUL-delimited on stdin (never embedded as literal Python-source strings or shell-argv tokens, and never newline-delimited — git permits literal newline bytes in file paths, which would misalign a newline-split), so paths containing quotes, backticks, newlines, or other shell metacharacters still compute correctly and cannot break out of the constructed command — mirroring the `count_added_lines` subprocess convention (Phase C5 Step 1), which pipes untrusted diff content via stdin for the same reason. Replace `<skill_base_dir>` with the "Base directory for this skill" path from your runtime context header:

```bash
canonical_key=$(printf '%s\0' "$file" "$root_cause_category" "$snippet_fingerprint" | python3 -c "
import sys
sys.path.insert(0, '<skill_base_dir>/../../scripts')
from normalize_diff import canonical_key
file, root_cause_category, snippet_fingerprint = sys.stdin.read().split('\0')[:3]
print(canonical_key(file, root_cause_category, snippet_fingerprint))
")
```

Unlike `count_added_lines` (where a subprocess failure only disables a heuristic), `canonical_key` is correctness-critical: it is the sole join key for ledger exact-match dedup. If this command exits non-zero or prints nothing, do NOT fall back to an empty or default key — abort the round and report `Error: canonical_key subprocess failed (round <N>, issue <i>): <error>` per FM-8 of `references/failure-modes.md`, the same way a malformed meta-critic response is handled.

**B3: Assign stable IDs and reconcile ledger** — follow the full algorithm in `references/iteration-policy.md` §Ledger Reconciliation Stage 1, executed in this order:

1. **Exact carry-forward:** new curated issue matches a prior ledger entry by `canonical_key` → carry forward the prior `id`; preserve provenance; set `status=open`; update `last_seen_round`.
2. **Reviewer-directed continuity:** process `prior_issue_actions[]` from each re-running reviewer:
   - `still_applies` → keep issue alive under same `id`; if reviewer also emitted a new raw finding, carry `id` even when `canonical_key` changed.
   - `superseded` → same as `still_applies`; continuity transfers to the curated issue built from `replacement_source_issue_id`.
   - `withdrawn` → remove that reviewer as an active source for the prior issue.
   - When attributable reviewers disagree: `still_applies` or `superseded` from any one reviewer keeps the issue alive.
3. **Reviewer-driven closure:**
   - All attributable re-running reviewers withdrew with no replacement → `status=withdrawn`.
   - Prior `accepted` or `modified` issue; attributable reviewers re-ran and did not re-affirm → `status=resolved` (implementer fixed it).
   - Prior `rejected` or `deferred` → NOT resolved by reviewer silence; stays as-is unless explicitly withdrawn.

Exact-match `canonical_key` wins when both paths would apply to the same new issue.

New issues (no prior match) get `id = AR-<run_id>-<seq>` where `seq` is zero-padded to 3 digits, incrementing per issue within the run (e.g. `AR-20260504T153022-001`). Set `first_seen_round = N`, `last_seen_round = N`, `status=open`. Copy `guidance_section` from the meta-critic's curated issue onto the ledger entry when present; on exact carry-forward keep the prior entry's value.

**B4: Write ledger** — write the full updated array to `.adversarial-review/ledger.json`.

**B5: Recompute convergence** — per `references/iteration-policy.md` §Convergence. A reviewer is `converged` when no `open` curated issue at or above `min_severity` is attributable to it.

---

## Dry-run exit

Dry-run mode only, at the end of Phase B; follow the file's Dry-run exit section, then stop.
Read `<skill_base_dir>/../../references/controller-terminal.md` in full now and follow it. Re-Read it if the conversation was compacted since you last read it.

---

## Round N — Implementer phase (apply mode only)

**Progress (see "## Progress signals"):** Mark `round_tasks['metacritic']` `completed` and `round_tasks['implementer']` `in_progress`. Then emit:
```
Round <N> — implementer applying fixes…
```

Before invoking the implementer, record the current HEAD commit SHA as `prior_round_baseline`:

```bash
git rev-parse HEAD
```

This SHA is used in Phase C4 (post-apply pass) and Phase C5 (re-engagement eligibility) to diff what the implementer changed this round.

Increment `agent_dispatches` by 1 for this implementer invocation.

Invoke the `implement-review` skill with:
- All open curated issues from the ledger (all severities — no `min_severity` filter; the implementer must verdict every open issue)
- Round number N
- Verdicts path: `.adversarial-review/verdicts-round-N.json`

Wait for `implement-review` to complete before proceeding.

After `implement-review` completes, update `head_sha` in `run.json` to the current HEAD so that legitimate advances within the review loop (implementer commits) do not trigger false drift warnings on the next round's Phase A0:

```bash
python3 -c "
import json, pathlib, subprocess
p = pathlib.Path('.adversarial-review/run.json')
d = json.loads(p.read_text())
d['head_sha'] = subprocess.check_output(['git', 'rev-parse', 'HEAD']).decode().strip()
p.write_text(json.dumps(d, indent=2))
"
```

---

## Round N — Phase C: Post-implementer update

**C1:** Read `.adversarial-review/verdicts-round-N.json`. If missing or malformed — fail the round per FM-9 of `references/failure-modes.md`:

```
Implementer error: missing verdict for issue(s) <id list>.
```

Verify every `open` issue the implementer was given has a verdict entry. `<id list>` enumerates the `AR-…` IDs for which no verdict was found. The run aborts. No ledger update is applied for Phase C of this round. Leave `round_tasks['implementer']` `in_progress` before aborting (see "## Progress signals" — Exit handling, "Other aborts").

Retain the parsed verdicts array as session-local `round_verdicts` for use in Phase C4 (it must survive the C2 status transitions and the C3 ledger write; do not discard it).

**C2:** Apply verdict-driven transitions — per `references/iteration-policy.md` §Ledger Reconciliation Stage 2. For each `open` issue with a verdict: set `status` to `accepted | modified | rejected | deferred`.

**C3:** Write ledger again — write full post-verdict state to `.adversarial-review/ledger.json`.

**Progress (see "## Progress signals"):** Mark `round_tasks['implementer']` `completed` and `round_tasks['postapply']` `in_progress`.

**C4:** Post-apply re-review pass (apply mode, after C3). Read `<skill_base_dir>/../../references/controller-phase-c4.md` in full now and follow it. Re-Read it if the conversation was compacted since you last read it.

**C5:** Recompute convergence and eligibility. Run `git diff <prior_round_baseline>` to determine which files the implementer touched. Re-engage converged reviewers per `references/iteration-policy.md` §Re-Engagement Rules:

| Reviewer | Re-engages when implementer touched... |
|---|---|
| generalist | any changed file |
| security | files matching configured or default security path globs, OR exactly `adversarial-review/agents/reviewer-security.md` |
| architecture | files matching the architecture scope map, OR exactly `adversarial-review/agents/reviewer-architecture.md` |
| iac | any file with extension `.tf`, `.tfvars`, `.tf.json`, any file named `pulumi.yaml`, `Pulumi.yaml`, or matching `Pulumi.<stack>.yaml`, any `.yaml`/`.yml`/`.json` file containing CloudFormation markers (`AWSTemplateFormatVersion`, `Type: AWS::`, or `"Type": "AWS::`), or `adversarial-review/agents/reviewer-iac.md` exactly |
| iac_ci | any `.tf`, `.tfvars`, or `.tf.json` file, OR any `.yml`/`.yaml` file under `.github/workflows/`, OR exactly `adversarial-review/agents/reviewer-iac-ci.md` |

A non-converged reviewer always runs next round regardless of which files changed. A `blocked` reviewer remains excluded for the rest of the run.

---

## Round N — Phase D: Post-implementer diff review (apply mode only)

Apply mode, every round after Phase C and before the Convergence / cap check.
Read `<skill_base_dir>/../../references/controller-phase-d.md` in full now and follow it. Re-Read it if the conversation was compacted since you last read it.

---

## Convergence / cap check

**Precondition — Phase D (re-engagement) MUST have run for this round before this
check is evaluated.** The convergence boolean is valid only after Phase D has folded
fix-induced regressions into the ledger and recomputed each reviewer's converged
status — evaluating it from the post-implementer ledger state without re-engagement
re-introduces issue #124 / issue #137 §3 (a reviewer re-engaged by the implementer's
own change never inspects that change, so the loop can terminate after one round
despite an introduced regression). Phase D's D1 skip conditions (no implementer
changes, or dry-run mode — unreachable in practice) are the only permitted bypass,
since in both cases there is nothing for a re-engaged reviewer to look at.

**Step 1: Compute the new-code metric (apply mode only).** If `mode == 'dry-run'`, skip this step and set `implementer_added_lines_this_round = 0`.

Compute the count of lines added since `prior_round_baseline` (the HEAD commit captured before the implementer ran this round). `prior_round_baseline` is the session-local variable already captured earlier in the Implementer phase of this round — use it directly; do not read it from `run.json`.

Set `implementer_added_lines_this_round = 0` as a defensive default before the computation below. Capture the raw diff text and compute `implementer_added_lines_this_round = count_added_lines(raw_text)`. Note: this diff reflects all uncommitted additions since `prior_round_baseline` — in forced follow-up rounds it may include prior rounds' working-tree changes even if the implementer made no new edits this round. Untracked files the implementer created were already staged with `git add -N` in Phase C4/D2, so they appear as additions in this diff.

Invoke `count_added_lines` via a one-line subprocess call. Replace `<skill_base_dir>` with the "Base directory for this skill" path from your runtime context header (e.g. `/Users/someone/.claude/plugins/.../adversarial-review/skills/review-loop-controller`):

```bash
implementer_added_lines_this_round=$(git diff "$prior_round_baseline" | python3 -c "
import sys
sys.path.insert(0, '<skill_base_dir>/../../scripts')
from normalize_diff import count_added_lines
print(count_added_lines(sys.stdin.read()))
")
```

If this command exits non-zero, emit a warning to the terminal — `"Warning: count_added_lines subprocess failed (path substitution error or import error); forced-round gate disabled for this round. implementer_added_lines_this_round set to 0."` — then set `implementer_added_lines_this_round = 0`.

**Step 2: Evaluate convergence, with the new-code gate.**

```
# Phase D (above) has already run: it re-engaged every reviewer whose scope the
# implementer touched this round, folded any fix-induced regressions into the ledger,
# and recomputed converged/eligible status. The check below READS that post-Phase-D
# state — it does not re-derive eligibility, and it must not run before Phase D.
converged = (every reviewer is converged/skipped/blocked) AND (no open issue >= min_severity)

if converged:
    # --- Verification gate (apply mode only; ticket #234) ---
    # Runs only when the run is about to converge, so the suite/linter executes
    # at most once per convergence attempt. Skipped in dry-run mode (the dry-run
    # exit fires before the implementer phase, so this point is unreachable there;
    # reported as "N/A (dry-run)" in the summary). Routes failures through the
    # existing Phase D pipeline — no bespoke ledger write.
    if mode == 'apply': run the verification gate per references/controller-verification-gate.md — it leaves converged true, or sets converged = false (findings routed, skip the new-code gate), or STOPs as cap-hit

    if converged:
        # new-code gate (unchanged) — only reached when the verification gate did
        # not route any findings this round.
        if force_round_min_new_lines > 0
           AND implementer_added_lines_this_round >= force_round_min_new_lines
           AND N < max_rounds:
            # The implementer wrote substantial new code that Phase D's narrow micro-diff
            # pass did not flag. Force one more round so the main reviewers see it in
            # full-PR context — next round's `build_reviewer_inputs.py` call feeds round N's micro-diff back as
            # implementer_changes_this_round.
            Append {round: N, lines: implementer_added_lines_this_round} to forced_rounds (a session-local list, initialised to [] in Pre-flight alongside the ledger).
            Emit to the terminal:
                "Forcing round <N+1>: <implementer_added_lines_this_round> lines added since prior_round_baseline exceed threshold force_round_min_new_lines=<force_round_min_new_lines>; running an additional full-context reviewer pass."
            # fall through to N += 1 — do NOT stop
        else:
            → STOP (determine outcome, produce terminal summary)
if N == max_rounds:
    # Reached on the non-converged path AND on the verification-gate fall-through
    # (where converged was set false and open high issues now exist) — in the
    # latter case this correctly STOPs as cap-hit with the unresolved failure.
    → STOP (cap-hit)
N += 1
```

**Gate semantics and guarantees:**

- The gate fires only inside the `converged` branch, i.e. only when Phase D's micro-diff pass produced no open issue at or above `min_severity`. When Phase D *does* find actionable issues the run is not converged and continues to N+1 normally, so the gate is moot — it never double-forces with Phase D.
- `max_rounds` is the hard backstop. The gate requires `N < max_rounds`, so it can never push past the cap. When `converged` is true but the gate is suppressed because `N == max_rounds`, the run STOPs with a converged outcome (not `cap-hit`; `cap-hit` applies only to the not-converged path). Note: the gate does not self-terminate via a zero-added-lines count — because the implementer edits the working tree without committing, `git diff "$prior_round_baseline"` in a forced follow-up round still sees the prior round's uncommitted additions; `implementer_added_lines_this_round` remains above the threshold and the gate would re-fire each round until `max_rounds` if reviewers continue to converge. Rely on `max_rounds`, not on the zero-count path, as the termination guarantee.
- Set `force_round_min_new_lines` to `0` to disable the gate entirely (preserves pre-gate behaviour).

Update `run.json` with the new round number before looping:

```bash
python3 -c "
import json, pathlib
p = pathlib.Path('.adversarial-review/run.json')
d = json.loads(p.read_text())
d['current_round'] = N
p.write_text(json.dumps(d, indent=2))
"
```

Loop back to Round N — Phase A

**Progress (see "## Progress signals"):** Once this round's convergence/cap decision is made — whether the run STOPs or loops to round N+1 — mark `round_tasks['postapply']` `completed` and emit:
```
Round <N> — post-apply pass complete.
```
(This is the last per-round signal; the next round, if any, re-creates the phase task set in Phase A. On the STOP path, emit this before producing the Terminal summary.)

---

## Terminal summary

Runs once the Convergence / cap check STOPs; follow the file's Terminal summary section.
Read `<skill_base_dir>/../../references/controller-terminal.md` in full now and follow it. Re-Read it if the conversation was compacted since you last read it.

---

## GitHub publishing

Runs after the terminal summary; follow the file's GitHub publishing section.
Read `<skill_base_dir>/../../references/controller-terminal.md` in full now and follow it. Re-Read it if the conversation was compacted since you last read it.

---

## Emit run metrics (durable log)

Runs after publishing resolves, and from the dry-run exit; follow the file's Emit run metrics section.
Read `<skill_base_dir>/../../references/controller-terminal.md` in full now and follow it. Re-Read it if the conversation was compacted since you last read it.
