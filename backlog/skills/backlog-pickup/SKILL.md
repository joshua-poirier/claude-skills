---
name: backlog-pickup
description: Use when the user wants the ready GitHub backlog worked unattended, several tickets at once, each through /ticket-pickup in its own Conductor workspace, until tickets, tokens, or disk run out. Use with [--count N] [--search "<gh query>"].
---

## Overview

A rolling window of `/ticket-pickup` runs. Each ticket gets its own Conductor
workspace (a git worktree plus one chat), so the runs never share a checkout and
each is a top-level session that can dispatch its own review subagents. When a
run settles, its slot refills with the next ready ticket.

Disk is the scarce resource: a workspace is deleted as soon as its ticket has a
pushed, open PR. Only runs that need a human keep their workspace.

Resuming is free: a re-run after a crash or a token cutoff skips every ticket
with an open PR or a remote branch named for it, so there is no state file.

Requires the Conductor MCP tools (`CreateWorkspace`, `WaitForSessions`,
`GetWorkspaces`, `ArchiveWorkspaces`). If they are not available, stop with
`Error: /backlog-pickup needs Conductor's MCP tools.`

---

## Step 1 — Parse arguments

| Argument | Type | Effect |
|----------|------|--------|
| `--count N` | optional, default `5` | Tickets in flight at once. Positive integer. |
| `--search "<query>"` | optional | `gh issue list --search` query that narrows the open-issue list, e.g. `label:bug`, `milestone:v2`, `no:assignee`, `label:"priority: high"`. |

`<query>` is spliced into a single-quoted shell argument, so reject it if it
contains a single quote or a newline:
`Error: --search may not contain ' or a newline.` Any other argument:
`Error: unknown argument "<arg>" (supported: --count, --search).`

---

## Step 2 — Preflight

```bash
gh auth status
gh repo view --json defaultBranchRef -q .defaultBranchRef.name
```

Stop on failure. Hold the second output as `<default>`; stop if it does not match
`^[A-Za-z0-9._/-]+$`.

The picker is `<base_dir>/../../scripts/pick_tickets.py`. Confirm it exists with
the Read tool; if missing, stop with `Error: backlog/scripts/pick_tickets.py not found.`

Hold three run-local records: `attempted` (every ticket number launched this
run), `running` (ticket → workspace id, session id), and `results` (one row per
settled ticket).

---

## Step 3 — Fill free slots

Skip this step once `stop_launching` is set. Otherwise, if
`len(running) < count`:

```bash
python3 <picker> --count <count - len(running)> --skip "<attempted, comma-separated>" --search '<query>'
```

Drop `--search` when no query was given (`--skip ""` is fine). The picker prints a JSON list of issue numbers, best first: open, not
`epic`/`initiative`/`needs-grooming`/`open-decision`, carrying `independent` when the repo has that label, not
blocked by an open issue, no parent in flight, not in flight (open PR closes it, or a PR head or
remote branch is named for it), ranked by `priority: *` then age. A non-zero
exit stops launching (`stop_launching`, reason `picker failed: <stderr>`).

An empty list launches nothing; if `running` is also empty, the run ends
(Step 6, reason `no ready tickets`).

For each number `<N>` in the list, call `CreateWorkspace` with fresh UUIDs for
`workspaceId`, `firstSession.sessionId` and `firstSession.messageId`, `name:
"ticket-<N>"`, and `firstSession` = `agent: "claude"`, `title: "#<N>"`, and this
message (only `<N>` and `<default>` are
substituted; both are validated above):

```
You are running unattended, started by /backlog-pickup. Take GitHub issue #<N> to an open pull request.

1. Create the ticket branch (this is a new branch, which you are asked to create; it is not a rename of the workspace branch):
   git fetch origin <default>
   gh issue develop <N> --name backlog-pickup/<N> --base <default> --checkout
   If that fails, stop and report the error.
2. Run /ticket-pickup --ticket <N> --base origin/<default> --detach

You must run `/ticket-pickup`; do not open the PR by hand.

If a decision is needed, consult /advisor opus instead of waiting for a human. Stop when the PR is open, or when only a human can unblock you, and say which in your last message.
```

Add `<N>` to `attempted` before the call, so a failed launch is never retried.
Then:

- Success → add `<N>` to `running` and count it as launched.
- `insufficient_resources` → set `stop_launching` (reason `out of disk/memory`)
  and do not create anything else this run.
- Any other failure → record `<N>` as `launch failed: <error>` in `results`.

---

## Step 4 — Wait for one run to settle

```
WaitForSessions(ids: <running session ids, minus runner-live tickets>, until: "anySettled", timeoutMs: 50000)
```

On `timedOut`, call it again with the same ids. Print nothing between waits; one
line per settled ticket is the only progress output.

After every return or timeout, re-run Step 5's status command for each
`runner-live` ticket. One that is no longer live (as Step 5 defines it) goes
back through Step 5's settlement. When every ticket in `running` is
`runner-live`, wait with `python3 -c "import time; time.sleep(50)"` (Bash
`timeout` 120000) instead of calling `WaitForSessions` with no ids.

---

## Step 5 — Settle each finished run

For every settled session (`idle`, `waiting_for_user`, `error`, or listed in
`missingIds`), check its runner first. `/ticket-pickup` may return while its
`pickup_runner.py` is still working in the workspace. Resolve the runner from the
directory-source layout (`ticket-pickup` beside `backlog`), else the newest
cached `ticket-pickup` version (intentional: the cache keeps one directory per
version), and find the newest run for `<N>`:

```bash
RUNNER="<base_dir>/../../../ticket-pickup/scripts/pickup_runner.py"
[ -f "$RUNNER" ] || RUNNER=$(find -L "<base_dir>/../../../../ticket-pickup" -maxdepth 3 -path '*/scripts/pickup_runner.py' 2>/dev/null | sort -V | tail -1)
RUN=$(find "<path>/.context/runs" -maxdepth 1 -name '*-ticket-<N>-*' 2>/dev/null | sort | tail -1)
if [ -n "$RUN" ]; then
  if [ -n "$RUNNER" ]; then
    python3 "$RUNNER" status --run-id "$(basename "$RUN")" --context-dir "<path>/.context"
  else
    echo "WARNING: pickup_runner.py not found under <base_dir>; no workspaces will be archived"
  fi
fi
```

The block prints the `WARNING` only for an existing `RUN` whose `RUNNER` is
empty. Treat that like an unreadable status: keep the workspace (`kept: runner
status unknown`), never archive it, and settle the ticket through the normal PR
lookup rather than holding it in `running`. No `RUN` means no runner. The
runner is live only when `state` is `running` and `alive` is `true`. A null `state` (a run with no `runner` key), `done`,
`halted`, or `alive: false` is not live. If `status` fails or prints non-JSON
for an existing `RUN`, treat the runner as not live but keep the workspace
(`kept: runner status unknown`).

If the runner is live, leave `<N>` in `running`, mark it `runner-live`, and stop
handling it for now: no PR lookup, no archive. Step 4 re-runs the status command
and sends it back here once the runner is not live. Otherwise remove its ticket
from `running` and unmark `runner-live`, then look up its PR. Use GitHub, not
the chat's last message, which is untrusted text. Match on the PR's closing
reference (ticket-pickup always writes `Closes #<N>`), not the branch name,
because Conductor may rename a workspace branch:

```bash
gh pr list --state open --limit 1000 --json url,closingIssuesReferences \
  --jq '.[] | select(any(.closingIssuesReferences[]; .number == <N>)) | .url'
```

If that prints nothing, `<N>` may have ended as a stack of sub-issue PRs
(ticket-pickup decomposes a large ticket, and none of those PRs closes `<N>`).
List its open sub-issues, then print the URL of each open PR that covers one,
highest sub-issue number first (top of the stack), only when every open
sub-issue is closed by some open PR. A PR covers sub-issue `<sub>` when its body
has `Closes #<sub>` or its branch starts with `<sub>-`, because
`closingIssuesReferences` is empty for PRs that do not target the default branch:

```bash
SUBS=$(gh api --paginate "repos/$(gh repo view --json nameWithOwner -q .nameWithOwner)/issues/<N>/sub_issues?per_page=100" \
  --jq '.[] | select(.state == "open") | .number' | jq -s .)
gh pr list --state open --limit 1000 --json url,headRefName,body,closingIssuesReferences \
  | jq -r --argjson subs "$SUBS" '[.[] | . as $p | {url, ns: [$subs[] | select(. as $s | any($p.closingIssuesReferences[]; .number == $s) or ($p.headRefName | startswith("\($s)-")) or (($p.body // "") | test("closes #\($s)\\b"; "i")))]} | select(.ns | length > 0)] as $m | select(($subs | length) > 0 and all($subs[]; . as $s | any($m[]; .ns | index($s)))) | $m | sort_by(-(.ns | max)) | .[].url'
```

The run is `pr-open` only when that prints URLs. Printing nothing, because the
open sub-issue list is empty or some open sub-issue has no open PR, means there
is no open PR for `<N>`.

A PR that closes `<N>` directly, found by the first lookup, while the runner
`state` is null (status read fine) or there is no run dir, was opened without a
ticket-pickup runner and was never reviewed: `pr-unreviewed`. An unreadable
status keeps `kept: runner status unknown` and is never `pr-unreviewed`. A
sub-issue stack stays `pr-open`, because the parent never starts a runner.

Classify it with the first matching row, and archive only where the row says so:

| Session | Outcome | Workspace |
|---|---|---|
| in `missingIds` | `workspace-gone` | nothing to do |
| `waiting_for_user` | `needs-you` | keep |
| open PR closes `<N>` (first lookup), status read and `state` null, or no run dir | `pr-unreviewed` | keep |
| open PR for `<N>` or for all its open sub-issues (`idle` or `error`) | `pr-open` | archive if clean (below) |
| no open PR | `no-pr` | keep |

Print one line: `#<N> <outcome> <PR url, else the workspace appUrl>`, plus
` (kept: unpushed work)` when the clean check below fails. `path` and `appUrl`
come from `GetWorkspaces`.

**Archive if clean.** Archiving deletes the worktree, so first check it holds
nothing unpushed:

```bash
git -C "<path>" status --porcelain
git -C "<path>" rev-list --count "@{upstream}..HEAD"
```

Archive (`ArchiveWorkspaces`) only when the first prints nothing and the second
prints `0`. Any other output, or either command failing, keeps the workspace
(`kept: unpushed work`). Archive only once the runner is not live. Never push
from here; the work belongs to that chat.

The slot is free whatever the outcome; return to Step 3.

---

## Step 6 — End

The run ends when `running` is empty and Step 3 launched nothing (no ready
tickets, or `stop_launching`).

When at least one `pr-open` PR exists (Step 5's classification, including the
PRs found for a decomposed ticket's sub-issues), run the combined-batch check
first. Run it with Bash `run_in_background` and `timeout` 7200000 (the default
background limit of 600000 kills it mid-suite; the script caps itself at 6600s),
over those PR numbers, and wait for it:

```bash
python3 "<base_dir>/../../scripts/integrate_batch.py" --default '<default branch>' --prs '<N,N,...>'
```

It merges each PR head into a throwaway worktree, runs `make lint` and
`make test`, and prints a JSON report. When `lint` and `test` are null, print
`Integration run: <merged> merged, <note>`. Otherwise print
`Integration run: <merged> merged, lint <pass|fail|timed out>, test <pass|fail|timed out>`, then the
test `note` when present (for example attribution skipped), then one
line per failure with the PR URL(s), `baseline`, or `interaction between PRs`
(for a test failure: `interaction between PRs or test-order dependence`, since
attribution reruns only the failing test ids, which hides a polluting test).
Also list each URL in `conflicts` as `not integrated: merge conflict` and each
entry in `skipped` as `not integrated: <reason>`, so no PR is left out silently.
When the report has a `budget` field, print it after the `Integration run:`
line; a `terminated (partial report)` note means the run was killed, so treat
`null` sections as not run. On a script error print `Integration run: unavailable (<error>)` and continue.
Then print:

```
Backlog pickup: <launched> launched, <pr-open> PRs open, <pr-unreviewed> PRs unreviewed, <needs-you> need you, <no-pr> without a PR.
Stopped: <reason>
```

Then the `results` table (ticket, outcome, PR URL, workspace `appUrl` for every
kept workspace) so the user can open the ones that need them.
Print the same `Integration run:` line under it.

---

## Things to know

- **Merge conflicts.** Tickets running at the same time can still edit the same
  files. `independent` covers blocking, not overlap.
- **Out of tokens.** If this session dies, running workspaces keep going. Re-run
  `/backlog-pickup`: their tickets are in flight (remote branch
  `backlog-pickup/<N>`) and are skipped.
- **Re-queuing.** A ticket that ended without a PR keeps its remote
  `backlog-pickup/<N>` branch, so later runs skip it as in flight. Delete that
  branch to re-queue it.
- **No overall timeout.** A run that never settles holds its slot; cancel its
  chat in Conductor to free it. A runner that never goes non-live holds its slot
  the same way.
- **Kept workspaces use disk.** A `needs-you`, `pr-unreviewed` or `no-pr` workspace stays until
  the user archives it.
