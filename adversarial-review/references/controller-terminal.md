# Controller terminal sections

## Dry-run exit

If `mode == "dry-run"`:
- Print all curated issues with `id`, `severity`, `title`, `location` from `.adversarial-review/ledger.json`.
- Print `round_summary` from `.adversarial-review/outputs/round-<N>/meta-critic.json`.
- Print: `Dry-run: stopping after first curation pass. No file edits or publish attempts.`
- Mark `round_tasks['metacritic']` `completed` (see "## Progress signals" in SKILL.md — dry-run exit). The `implementer` and `postapply` tasks were not created in dry-run mode.
- Before stopping, emit the run-metrics record per `## Emit run metrics`, with
  `outcome = "dry-run"`, `mode = "dry-run"`, and `publish_status = "skipped:dry-run"`.
  Build `detail` from the values accumulated so far (`rounds_run = N` where N is
  the current round counter; `agent_dispatches` as counted; `issue_counts` from
  the curated ledger; `forced_rounds = []`). Also set
  `post_implementation_review = { enabled: <bool from run.json>, runs: [] }` (the
  implementer/post-impl phases never run in dry-run; `post_impl_review_runs` was
  initialised to `[]` in Pre-flight and remains empty at dry-run exit).
- Stop. Do not proceed to the implementer phase. Record publish status as `skipped:dry-run`.

---

## Terminal summary

Determine outcome per `references/iteration-policy.md` §Run Outcomes by evaluating these conditions **in order** and using the FIRST that matches:

1. `incomplete` — at least one **primary** reviewer (`generalist` or `security`) that was eligible this run (final status not `skipped`) has final status `blocked`. This is evaluated first because a dropped core dimension invalidates a clean-looking pass; it takes precedence over `degraded`, `cap-hit`, and every `converged-*` outcome. (Open issue IDs are still printed below, so `cap-hit` information is not lost when both conditions hold.)
2. `degraded` — no primary is blocked (condition 1 did not fire), but at least one **non-primary** reviewer (`architecture`/`iac`/`iac_ci`) eligible this run has final status `blocked` **and its scope genuinely matched**: `iac`/`iac_ci` are eligible (not `skipped`), or `architecture` has `scope_genuinely_matched == true` (its scope-map filter matched ≥ 1 diff file on the blocking dispatch — NOT the best-effort fallback path). A non-primary block that does NOT meet the genuine-match condition (e.g. architecture dispatched via fallback only, `scope_genuinely_matched == false`) does not satisfy this condition and falls through to condition 4. Like condition 1, this keys on final status `blocked` regardless of block reason (so an FM-7 block of a scope-matched non-primary also lands here).
3. `cap-hit` — round cap reached with >= 1 open issue >= min_severity, OR the run stopped while the last `verification_runs` entry contains a `failed` command (the verification gate's early cap-hit stop, a skipped ledger integration, or a `deferred`/`rejected` verdict can all leave no open issue, so the failure is read from `verification_runs` directly).
4. `converged-with-blocked-reviewers` — converged, but >= 1 (non-primary) reviewer's final status is `blocked` and it did NOT meet condition 2's genuine-scope-match test (e.g. architecture dispatched via the best-effort fallback only).
5. `converged-with-unresolved-issues` — converged, but >= 1 issue is `deferred` or `rejected`.
6. `converged-clean` — every reviewer converged/skipped; no open issue >= min_severity.

This ordered evaluation is the **authoritative** outcome classification, applied
here regardless of which `→ STOP` branch fired in the Convergence / cap check —
those labels are control-flow markers, not final outcome strings. Earlier
conditions always win: a cap-hit run with a blocked primary is still `incomplete`
(condition 1 over 3); a cap-hit run with a blocked scope-matched non-primary is
still `degraded` (condition 2 over 3); a run with both a blocked primary and a
blocked scope-matched non-primary is `incomplete` (condition 1 over 2). The
underlying signal is never lost: open-issue IDs are printed below and the
run-metrics record still carries `rounds_run` and the open-issue count in
`detail`, even when the headline outcome differs.

Print the terminal summary in this shape:

```
## Adversarial Review

Outcome: <incomplete | degraded | converged-clean | converged-with-unresolved-issues | converged-with-blocked-reviewers | cap-hit>
Rounds run: <int>
Coverage loss: <"none" if no reviewer ended blocked; otherwise one line per blocked reviewer, each as "- <reviewer> (<primary|supplementary>): no coverage this run (blocked: <reason>)". This line enumerates every blocked reviewer regardless of the terminal outcome — the enumeration is NOT gated on the outcome string. When the outcome is `incomplete`, at least one line names a primary reviewer; when the outcome is `degraded`, at least one line names a supplementary reviewer whose scope matched this run (and no primary reviewer is blocked).>

Verdicts:
- accepted: <count>
- modified: <count>
- rejected: <count>
- deferred: <count>

Open issue IDs:
- AR-<id> (if any open issues remain)

Forced rounds (new-code gate): <"none" if forced_rounds is empty; otherwise a comma-separated list like "round 1 (80 lines), round 3 (120 lines)">

Unresolved verification failure: <"none" unless the last verification_runs entry contains a failed command; otherwise each failed command's cmd_signature, comma-separated>

Verification gate: <evaluate in order; emit the first matching branch>
  1. dry-run mode → "N/A (dry-run)" (the gate never runs in dry-run)
  2. verification_runs is empty → "not reached" (the run ended before any convergence attempt)
  3. otherwise → one line per entry in verification_runs, each rendering its round and per-command outcomes:
       "round <N> — <FAILED if any command failed | passed if all passed | inconclusive>: <per-command details>"
     where each command renders as:
       - status "passed":       "<kind> — passed (<duration_seconds>s)"
       - status "failed":       "<kind> — FAILED (rc=<returncode>, <duration_seconds>s)"
       - status "inconclusive": "<kind> — not executed: <reason>"
     Every inconclusive command is emitted individually by kind and reason — never aggregated or omitted (no silent skip; ticket #234 requirement).

Post-implementation review: <evaluate these in order; emit the first that matches>
  1. dry-run mode → "N/A (dry-run)" (implementer never ran)
  2. post_implementation_review == false → "disabled" (the gate was off for the
     whole run; gated-off is a per-run boolean, so per-round detail is recorded
     only in the run-metrics `runs` field, not here)
  3. enabled, and post_impl_review_runs is empty or every entry has
     skip_reason="no-implementer-changes" → "no implementer changes any round"
  4. enabled, with >= 1 round that ran → per-round list over post_impl_review_runs:
      ran=true → "round N (ran, M findings)"
      skip_reason="no-implementer-changes" → "round N (skipped — no changes)"
     e.g.: "round 1 (ran, 2 findings), round 2 (skipped — no changes)"
     (skip_reason="gated-off" cannot occur in this branch — it only appears when
     post_implementation_review == false, handled by case 2 above.)

Head drift: <"none" if head_drifted is false; "detected — review may have operated on stale state" if head_drifted is true>

<details>
<summary>Per-round summaries</summary>
Round 1: <meta-critic round_summary>
Round 2: <meta-critic round_summary>
</details>

<details>
<summary>Details</summary>
Per-reviewer rounds: generalist=<int>, security=<int>, architecture=<int|skipped>, iac=<int|skipped>, iac_ci=<int|skipped>
Blocked reviewers: <list or "none">
Repair retries: <"none" if no reviewer needed a repair retry; otherwise one entry per reviewer that triggered one, as "<reviewer> (round N): recovered" or "<reviewer> (round N): still blocked — <reason>">
Per-issue verdicts, reviewers, and justifications
</details>

Publish status: <status>
```

If any reviewer was `blocked` for the entire run, list them explicitly by name in the terminal output.

Issues below `min_severity` are included in the terminal summary but do not affect the outcome determination.

---

## GitHub publishing

1. Check `publish_summary != never` — else record `skipped:disabled` and stop.
2. `gh --version` exits 0 — else record `skipped:gh-not-found` and stop.
3. `gh auth status` exits 0 — else record `skipped:gh-not-authenticated` and stop.
4. `gh pr view --json number,url,state` → `state == "OPEN"` — else record `skipped:no-open-pr` and stop.
5. `mode != "dry-run"` — else record `skipped:dry-run` and stop.
6. If all checks pass: run `gh pr comment --body "<summary>"`. A non-zero exit → record `failed` (include exit code and stderr). Publish failure does NOT fail the run — the local review outcome is unaffected.

---

## Emit run metrics (durable log)

After publishing is resolved (so `publish_status` is final), emit one durable
run-metrics record. This runs for the normal terminal-summary outcomes
(`converged-clean`, `converged-with-unresolved-issues`,
`converged-with-blocked-reviewers`, `cap-hit`, `incomplete`, `degraded`) and for the dry-run stop
(`outcome = "dry-run"`, `publish_status = "skipped:dry-run"`). It does NOT run
on degenerate pre-round exits (empty-diff, no-eligible-reviewers,
strict-head-abort). Mid-run aborts write their record per `## Mid-run aborts`.

Assemble the `detail` object from values already computed this run:

- `base_ref`, `head_sha` (from `run.json`), `head_drifted`
- `rounds_run` = the final round number N; `max_rounds`
- `reviewers_configured` = the resolved reviewer list for this run
- `skipped_reviewers` = reviewers whose final status is `skipped`
- `per_reviewer_rounds` = the per-reviewer round counts from the Details block
  (use integer `0` for skipped/never-run reviewers)
- `blocked_reviewers`, `forced_rounds`, `agent_dispatches`
- `issue_counts`: `total` = ledger length; `open` = count of `status == "open"`;
  `by_status` = counts of `accepted/modified/rejected/deferred/resolved/withdrawn`
- `publish_status`
- `guidance_sections`: do NOT put it in the detail JSON — the command below computes it with `run_metrics.count_guidance_sections` over every entry in `.adversarial-review/ledger.json` regardless of status, with `known_slugs` read by `run_metrics.load_guidance_slugs` from the `## Slugs` bullets of `references/guidance-sections.md`. Phase C4 post-apply entries carry no `guidance_section` and are not counted. If that computation fails the key is omitted and a `Warning: guidance_sections omitted: ...` line is printed to stderr; the record is still written.
- `post_implementation_review`: `{ enabled: <bool from run.json>, runs: post_impl_review_runs }`

`run_metrics.build_record` accepts an arbitrary `detail` dict (see `adversarial-review/scripts/run_metrics.py`), so every field except `guidance_sections` is a pure addition to the assembled object.

Then write the record via the helper. Substitute `<skill_base_dir>` with the
"Base directory for this skill" path from your runtime context header (same
substitution used by `count_added_lines` in SKILL.md). This path is always absolute in the
runtime context; never substitute a relative path here or `sys.path.insert` will
resolve incorrectly when CWD is not the repo root. Also substitute `<repo_root>`
with the absolute repo root (parent of `adversarial-review/`), derived from
`<skill_base_dir>` by stripping three trailing path components. Substitute
`<mode>` with the run's `mode` from `run.json` — `apply` on this terminal-summary
path (the dry-run route overrides it to `dry-run`):

```bash
python3 -c "
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path('<skill_base_dir>').parent.parent / 'scripts'))
from run_metrics import build_record, count_guidance_sections, load_guidance_slugs, write_record
detail = json.loads(sys.stdin.read())
try:
    ledger = json.loads(Path('.adversarial-review/ledger.json').read_text())
    slugs = load_guidance_slugs(Path('<skill_base_dir>').parent.parent / 'references' / 'guidance-sections.md')
    detail['guidance_sections'] = count_guidance_sections(ledger, slugs)
except Exception as e:
    print(f'Warning: guidance_sections omitted: {e}', file=sys.stderr)
rec = build_record(
    run_id='<run_id>',
    plugin='adversarial-review',
    mode='<mode>',
    outcome='<outcome>',
    detail=detail,
)
print(write_record(rec, root='<repo_root>'))
" <<'JSON'
<detail JSON object>
JSON
```

This emit is **best-effort**: if the command exits non-zero, emit a warning to
the terminal — `"Warning: failed to write run-metrics log; continuing."` — and
do not fail the run. The log is carried by the user's normal commits; the
controller never auto-commits it.

---

## Mid-run aborts

On any mid-run abort after `init_run.py` (the "Other aborts" cases of SKILL.md
"## Progress signals"), or when you cannot finish the loop, run this from the same
directory as `init_run.py`, with the same `<skill_base_dir>` / `<repo_root>`
substitution as "## Emit run metrics":

```bash
python3 <skill_base_dir>/../../scripts/abort_record.py --reason <slug> --root <repo_root>
```

`<slug>` is one of:

- `meta-critic-unparseable`: meta-critic output could not be parsed
- `ledger-failed`: ledger reconcile or update failed, including missing verdicts
- `agent-dispatch-failed`: an agent could not be dispatched
- `script-failed`: another script exited non-zero or returned a non-ok status
- `cannot-continue`: anything else

Then print the terminal summary with `Outcome: incomplete` and the reason, and
stop. If the command exits non-zero (unreadable `run.json`, failed write), warn,
still print the summary and stop; the runner then halts
`review-incomplete:no-record`. Do not ask what to do next and do not hand-edit
`ledger.json`.
