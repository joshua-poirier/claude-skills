# backlog scripts

## `bug_loop.py` — work the bug backlog until the session budget runs low

Picks the highest-impact ready `bug` ticket, runs `/ticket-pickup` on it
headlessly, and repeats until the usage allowance is nearly spent.

```bash
python3 backlog/scripts/bug_loop.py [--session-limit PCT] [--weekly-limit PCT] [--ticket-timeout MIN]
```

Run it from a checkout of the repo with `gh` authenticated and `claude`
installed. It is not a skill; nothing invokes it for you.

| Option | Default | Meaning |
|--------|---------|---------|
| `--session-limit PCT` | `25` | Continue only while the remaining five-hour allowance, when the CLI reports one, is **above** `PCT`. A number from 0 to 100; anything else is rejected. |
| `--weekly-limit PCT` | `5` | Continue only while the remaining seven-day allowance is **above** `PCT`. A number from 0 to 100; anything else is rejected. |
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
   read the remaining allowance of every window from that run's own output,
   print `#N ok|FAILED pr=<url|n/a> remaining=<window pct%, …|unknown>`, and
   stop if a window is at or below its limit. Both limits are checked after the
   ticket completes, so a single run can go past them.

A failed ticket (non-zero exit, error result, timeout, branch already exists)
is skipped for the rest of the run. Nothing is retried.

### Reading usage

`claude -p … --output-format stream-json --verbose` emits a `rate_limit_event`
whose `rate_limit_info.unifiedWindows` maps a window name to a 0–1
`utilization` fraction. Claude 2.1.325 and 2.1.332 report only `seven_day`;
2.1.302 also reported `five_hour`. The statusline `rate_limits` field does not
fire under `-p`. The loop takes the last such event in each iteration's output
and computes `remaining% = (1 - utilization) * 100` for every window; a value
above 1 counts as 0 remaining, and a negative or non-numeric one is ignored.
The event is undocumented, so the reader is isolated in `read_remaining()` and
can be swapped if the CLI changes.

### Usage verdicts

| Verdict | When | What the loop does |
|---------|------|--------------------|
| `low` | `five_hour` ≤ `--session-limit` or `seven_day` ≤ `--weekly-limit` | stops with `low-budget` |
| `unknown` | neither window is reported (no event, or no usable value) | prints `usage unknown` and continues |
| `ok` | otherwise | continues |

Unknown usage does not stop the loop: on the current CLI a failed run that
produced no event would otherwise end every run after one ticket. Two signals
stop it instead, and neither logs the ticket as `FAILED`:

- **Exhaustion.** The last `rate_limit_event` has `status: "rejected"`, or the
  `result` has `api_error_status: 429`. The loop stops with `usage-exhausted`.
- **Permission denial.** A `result` with a non-empty `permission_denials` is not
  `ok`, even though the child reports `is_error: false`. The loop prints
  `#N FAILED (permission denied: <tool> <first word of command>)` and stops with
  `permission-denied`, because every later ticket would hit the same denial.
  Only the tool name and the command's first word are printed, never its other
  arguments or leading `NAME=value` assignments.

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
- **First iteration.** There is no pre-loop budget probe, so `--session-limit`
  and `--weekly-limit` only gate iterations after the first. Check your headroom before
  starting.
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
