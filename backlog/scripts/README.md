# backlog scripts

## `bug_loop.py` — work the bug backlog until the session budget runs low

Picks the highest-impact ready `bug` ticket, runs it through
`ticket-pickup/scripts/pickup_runner.py`, and repeats until the usage allowance
is nearly spent.

```bash
python3 backlog/scripts/bug_loop.py [--session-limit PCT] [--weekly-limit PCT] [--ticket-timeout MIN]
```

Run it from a checkout of the repo with `gh` authenticated and `claude`
installed. The runner owns the usage reading and permission-denial policy. It is not a skill; nothing invokes it for you.

| Option | Default | Meaning |
|--------|---------|---------|
| `--session-limit PCT` | `25` | Continue only while the remaining five-hour allowance, when the CLI reports one, is **above** `PCT`. A number from 0 to 100; anything else is rejected. |
| `--weekly-limit PCT` | `5` | Continue only while the remaining seven-day allowance is **above** `PCT`. A number from 0 to 100; anything else is rejected. |
| `--ticket-timeout MIN` | `max_run_minutes` from `pickup_runner.py preflight` | Kill one ticket's runner process group after `MIN` minutes. The ticket counts as failed. |

### Selection (deterministic, no LLM)

Open issues labelled `bug`, minus:

- `epic` / `initiative` / `needs-grooming` / `open-decision` tickets
- tickets an open PR closes, or named by an open PR's head branch or a remote
  branch (`ticket-510-…`, `…/510-…`)
- tickets blocked by an open issue (native GitHub "blocked by" dependency, or a
  `Blocked by: #N` line in the body)
- sub-issues whose parent is in `--skip`, has an open PR, or has a remote
  branch named for it
- tickets already attempted in this run, whether they succeeded or failed

If the repo has an `independent` label, only tickets carrying it are eligible;
without that label this filter is skipped. Ranking is `priority: critical` >
`high` > `medium` > `low` > unlabelled, then oldest first, then lowest number.
`/backlog-labels` sets these labels, but the loop works without it.

### Each iteration

Once, before the loop, `pickup_runner.py preflight` checks that the child's
tools are permitted. A halt stops the loop with its message (exit 1). Preflight
also supplies the first usage verdict and `max_run_minutes`.

1. `git fetch origin`, refuse to continue if tracked files have uncommitted
   changes, then `git checkout -b bug-loop/<N> --no-track origin/main`. Every
   bug branches from `origin/main`, never from the previous iteration's branch.
2. `pickup_runner.py run --new --ticket N --base origin/main` as a foreground
   child in its own process group. On `--ticket-timeout` the group is killed.
3. `ok` is read from the run's `run.json`: `phase6` is `success` and
   `loop_review.outcome` is `converged`. The loop prints
   `#N ok|FAILED pr=<url|n/a> remaining=<window pct%, …|unknown>` and asks
   `pickup_runner.py status` for the usage verdict and `halt_reason`. Limits are
   checked after the ticket completes, so a single run can go past them.

A failed ticket (not `ok`, timeout, branch already exists) is skipped for the
rest of the run. Nothing is retried.

### Usage verdicts

| Verdict | When | What the loop does |
|---------|------|--------------------|
| `low` | `five_hour` ≤ `--session-limit` or `seven_day` ≤ `--weekly-limit` | stops with `low-budget` |
| `unknown` | the runner reports no usable window | prints `usage unknown` and continues |
| `ok` | otherwise | continues |

These halts stop the loop instead:

- **`usage-exhausted`.** The child died of an exhausted allowance. The loop
  stops with `usage-exhausted`, exit 0, and the ticket is not logged `FAILED`.
  A preflight probe that hits it stops the same way.
- **`permission-denied…`.** The loop prints `#N FAILED (<reason>)` and stops
  with `permission-denied`, because every later ticket would hit the same
  denial; a `blocked:<step>` halt from a step that was also denied a tool stops
  it the same way.

### Stop reasons and exit codes

The last stdout line is `stopped: <reason>`.

| Exit | Meaning |
|------|---------|
| `0` | `no-candidates` (nothing eligible left), `low-budget` or `usage-exhausted` |
| `1` | Error: `git`/`gh` failed, blocker lookups failed for every candidate (an outage is not reported as an empty backlog), or the working tree is dirty; or `permission-denied` |
| `130` | Interrupted (Ctrl-C) |

### Things to know

- **Security.** The loop feeds ticket text to an unattended agent. Pre-allow
  only the narrow `Bash(git …)`, `Bash(gh …)` and test commands
  `/ticket-pickup` needs in your Claude settings, never a permission-bypass
  flag, and run it only against repos whose bug reporters you trust. A run that
  is denied a tool stops the loop with `permission-denied`; pre-allow what it
  needs and start again.
- **Branch state.** The script leaves you on the last `bug-loop/<N>` branch.
  Untracked files are ignored by the dirty-tree check; edits to tracked files
  stop the run (exit 1) so one ticket's leftovers never reach the next.
- **Large backlogs.** The issue list is capped at 1000; a warning is printed if
  the cap is hit.

Out of scope: waiting for the limit window to reset, non-bug tickets, parallel
iterations, retrying failed tickets.

## `pick_tickets.py` — ready-ticket picker for `/backlog-pickup`

```bash
python3 backlog/scripts/pick_tickets.py --count N [--search "<gh query>"] [--skip 12,34]
```

Prints a JSON list of up to `N` issue numbers, best first. Eligibility and
ranking are `bug_loop.py`'s (see Selection above) without the `bug` filter;
`--search` narrows the open-issue list with any `gh issue list --search` query,
and `--skip` drops numbers the caller has already launched. Exits 1 with
`error: …` on `gh` failure.
