# backlog scripts

## `bug_loop.py` — work the bug backlog until the session budget runs low

Picks the highest-impact ready `bug` ticket, runs `/ticket-pickup` on it
headlessly, and repeats until the five-hour usage allowance is nearly spent.

```bash
python3 backlog/scripts/bug_loop.py [--session-limit PCT] [--ticket-timeout MIN]
```

Run it from a checkout of the repo with `gh` authenticated and `claude`
installed. It is not a skill; nothing invokes it for you.

| Option | Default | Meaning |
|--------|---------|---------|
| `--session-limit PCT` | `25` | Continue only while the remaining five-hour allowance is **above** `PCT`. A number from 0 to 100; anything else is rejected. |
| `--ticket-timeout MIN` | `45` | Kill one ticket's `claude` run after `MIN` minutes. The ticket counts as failed. |

### Selection (deterministic, no LLM)

Open issues labelled `bug`, minus:

- `epic` / `initiative` / `needs-grooming` / `open-decision` tickets
- tickets an open PR closes, or named by an open PR's head branch or a remote
  branch (`ticket-510-…`, `…/510-…`)
- tickets blocked by an open issue (native GitHub "blocked by" dependency, or a
  `Blocked by: #N` line in the body)
- tickets already attempted in this run, whether they succeeded or failed

If the repo has an `independent` label, only tickets carrying it are eligible;
without that label this filter is skipped. Ranking is `priority: critical` >
`high` > `medium` > `low` > unlabelled, then oldest first, then lowest number.
`/backlog-labels` sets these labels, but the loop works without it.

### Each iteration

1. `git fetch origin`, refuse to continue if tracked files have uncommitted
   changes, then `git checkout -b bug-loop/<N> --no-track origin/main`. Every
   bug branches from `origin/main`, never from the previous iteration's branch.
2. `claude -p "/ticket-pickup --ticket N --base origin/main" --output-format stream-json --verbose`
3. Find the PR URL (from the run's final message, else `gh pr view bug-loop/<N>`),
   read the remaining allowance from that run's own output, print
   `#N ok|FAILED pr=<url|n/a> remaining=<pct>%`, and stop if remaining is at or
   below `--session-limit`.

A failed ticket (non-zero exit, error result, timeout, branch already exists)
is skipped for the rest of the run. Nothing is retried.

### Reading usage (spike outcome)

`claude -p … --output-format stream-json --verbose` emits a `rate_limit_event`
whose `rate_limit_info.unifiedWindows.five_hour.utilization` is a 0–1 fraction
(observed `0.28` on claude 2.1.302). The statusline `rate_limits` field does
not fire under `-p`. The loop takes the last such event in each iteration's
output; `remaining% = (1 - utilization) * 100`. The event is undocumented, so
the reader is isolated in `read_remaining_pct()` and can be swapped if the CLI
changes.

### Fail-closed behaviour

If remaining usage cannot be determined (no `rate_limit_event`, a non-numeric
value, or one outside 0–1), the loop stops with `usage unknown — failing closed`
instead of risking the whole allowance. That includes a failed run that never
produced the event (crash, auth error, timeout): that ticket is skipped, then
the loop stops.

### Stop reasons and exit codes

The last stdout line is `stopped: <reason>`.

| Exit | Meaning |
|------|---------|
| `0` | `no-candidates` (nothing eligible left) or `low-budget` |
| `1` | Error: `git`/`gh` failed, blocker lookups failed for every candidate (an outage is not reported as an empty backlog), or the working tree is dirty |
| `2` | `usage-unknown` (fail closed) |
| `130` | Interrupted (Ctrl-C) |

### Things to know

- **Security.** The loop feeds ticket text to an unattended agent. Pre-allow
  only the narrow `Bash(git …)`, `Bash(gh …)` and test commands
  `/ticket-pickup` needs in your Claude settings, never a permission-bypass
  flag, and run it only against repos whose bug reporters you trust. A run that
  stalls on a permission prompt shows up as `FAILED` with no PR.
- **First iteration.** There is no pre-loop budget probe, so `--session-limit`
  only gates iterations after the first. Check your headroom before starting.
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
