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
| 2026-09-20 | manual | - | n/a | Log convention established (#393); no QA passes recorded yet. |

**Type** is one of:
- `manual` — a human ran `/adversarial-plan-review` against a real or synthetic plan and inspected the output by hand.
- `automated` — a scripted/CI run, e.g. `pytest adversarial-plan-review/scripts/tests/`.
- `fixture` — a pass through the fixtures corpus in `scripts/tests/fixtures/` (see `references/output-schema.md` and that directory's own `README.md`).

**Outcome** is a short verdict: `pass`, `fail`, `regression`, or `n/a` for a
process/convention entry like the seed row above.
