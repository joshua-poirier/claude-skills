# QA Log — adversarial-plan-review

Convention for recording manual and automated QA passes over this plugin's
behavior, so contributors can sanity-check current behavior against past runs
instead of relying solely on tribal knowledge.

Append one row per pass — do not edit or delete prior rows (this is an
append-only log, not a task tracker). `Run ID` is the `run_id` from
`.adversarial-plan-review/run.json` or `adversarial-plan-review-log/<run_id>.json`
when available; use `-` for a pass that predates or doesn't produce one.

| Date (UTC) | Type | Run ID | Outcome | Notes |
|---|---|---|---|---|
| 2026-09-20 | manual | - | n/a | Log convention established (#393). |
| 2026-09-21 | manual | 20260921T024958 | fail (decompose-required) | Dogfooding run against this ticket's own implementation plan: 714 estimated LOC ≥ 300 threshold, gate fired before Phase 1 ran. Re-run with `--allow-large` (see next row). |
| 2026-09-21 | manual | 20260921T025545 | fail (integrity-violation, false positive) | Re-run of the same plan with `--allow-large`: 7 issues curated and revised normally, but the working-tree integrity guard tripped on two *unrelated* concurrent Conductor workspaces (`basseterre`, `georgetown`) appearing in `git worktree list` — confirmed by the operator as pre-existing, unrelated workspaces, not something the plan-reviser did. The run was manually continued past this false positive; the tooling has no way to record a second outcome for the same `run_id` once one has been written, so this file's `integrity-violation` entry is the only durable record — the plan-reviser's actual output (7/7 verdicts, 3 accepted/4 modified) is not separately logged. |

**Type** is one of:
- `manual` — a human ran `/adversarial-plan-review` against a real or synthetic plan and inspected the output by hand.
- `automated` — a scripted/CI run, e.g. `pytest adversarial-plan-review/scripts/tests/`.
- `fixture` — a pass through the fixtures corpus in `scripts/tests/fixtures/` (see `references/output-schema.md` and that directory's own `README.md`).

**Outcome** is a short verdict: `pass`, `fail`, `regression`, or `n/a` for a
process/convention entry like the seed row above.
