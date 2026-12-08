---
name: epic-pickup
description: Sequential, DAG-projected epic implementation — reads an epic, derives its dependency order via dag.py, and drives /ticket-pickup once per node into a single stacked PR chain. Use with --epic <N> [--tickets <csv>].
---

## Overview

Thin orchestrator loop. Reads an epic's children into a dependency DAG — from the epic's native GitHub sub-issues and their "blocked by" dependencies, falling back to `- [ ] #NNN` checklist lines in the epic body and `Blocked By:` lines in child bodies for epics that predate native links — projects it onto one linear order, and runs `ticket-pickup:ticket-pickup` per node sequentially so the epic yields a single stacked PR chain — each ticket's PR based on the previous ticket's branch. Intended for unattended overnight runs.

**Depends on:** `epic-pickup/scripts/dag.py` (T4, #449), `epic-pickup/scripts/epic_state.py` (T5, #447), `epic-pickup/scripts/epic_node.py` (T23 #576, T24 #577), `ticket-pickup:ticket-pickup`'s `--base <ref>` flag (T6, #444).

This skill re-implements no parsing, linearization, closure-validation, or resume-state logic — all of that lives in `dag.py` and `epic_state.py` and is invoked, not duplicated. Per-node branch setup, the lock, the capability probe and node confirmation live in `epic_node.py`.

Each node's `ticket-pickup:ticket-pickup` invocation via the `Skill` tool (Step 5) is synchronous and unbounded — no hard timeout exists — so a hung node stalls the rest of the stack; watch the per-node progress output (Step 5) to distinguish a slow node from a hung one. `gh` CLI calls in this skill are not retried, consistent with `dag.py` and `ticket-pickup`'s own established precedent — a transient `gh` failure surfaces as a halt, and re-running `/epic-pickup` resumes at the same node.

---

## Step 1 — Parse arguments

| Argument | Type | Effect |
|----------|------|--------|
| `--epic <N>` | required | GitHub issue number for the epic |
| `--tickets <csv>` | optional | Comma-separated ticket numbers — implement only this subset (default: all of the epic's children) |

If `--epic` is not provided, prompt interactively:

```
No epic number provided. Enter the GitHub issue number for the epic:
```

Accept only a positive integer. On invalid input, fail with:

```
Error: epic number must be a positive integer (e.g. --epic 443).
```

If `--tickets` is provided, validate it against `^[0-9]+(,[0-9]+)*$` (comma-separated positive
integers only, no spaces, no other characters) before it is used anywhere else in this skill —
this is what keeps it safe to splice into the Step 3 command line unquoted. On mismatch, halt:

```
Error: --tickets must be a comma-separated list of positive integers (e.g. --tickets 444,447).
```

---

## Step 2 — Infer GitHub repository

```bash
git remote get-url origin
```

Parse the output to extract `owner/repo`. Handle all common remote formats:
- HTTPS: `https://github.com/<owner>/<repo>[.git][/]` → `<owner>/<repo>`
- SSH (scp-like): `git@github.com:<owner>/<repo>[.git][/]` → `<owner>/<repo>`
- SSH (URL): `ssh://git@github.com/<owner>/<repo>[.git][/]` → `<owner>/<repo>`

Normalise by stripping any trailing `.git` and trailing `/`. Prefer
`gh repo view --json nameWithOwner -q .nameWithOwner` when available, falling back to the
manual parse above. Store as `github_repo`. On failure or unparseable output, abort:

```
Error: could not infer GitHub repository from git remote.
Ensure origin is set to a GitHub remote, then retry.
```

---

## Helper-script output contract

Every `python3 <script>` invocation in this skill (`dag.py` in Step 3, `epic_state.py` and `epic_node.py` in Steps 4–5) is expected to print exactly one JSON line and exit 0 or 1 as documented for that call. A `"status": "halt"` JSON line with exit 1 is a documented shape, not unexpected output. If a command instead exits non-zero with output that isn't the documented JSON shape, or prints nothing at all, halt:

```
Halt: <script> returned unexpected output (exit <code>): <first 200 chars of output>
```

This applies uniformly to every helper-script call below and is not repeated at each call site. For any `epic_state.py` call (Steps 4–5 — `load`, `init`, `next-node`, `resume-base`, `mark-complete` — all of which run after the epic lock is acquired earlier in Step 4), this halt also runs `epic_node.py unlock` first, consistent with every other halt path in Steps 4–5 — otherwise a malformed-output halt here would leave the lock stuck, contradicting Step 4's guarantee that a halted run resumes without manual lock cleanup. `dag.py`'s call in Step 3 runs before the lock exists, so no removal applies there.

---

## Step 3 — Derive the linear order

Resolve `dag.py`'s absolute path the same way `ticket-pickup`'s SKILL.md resolves its scripts: `<base_dir>/../../scripts/dag.py`. Use the Read tool to confirm it exists — if missing, this is a corrupted install; abort with:

```
Error: epic-pickup/scripts/dag.py not found.
```

Run it:

```bash
python3 <dag_path> --epic "<epic>" --repo "<github_repo>" $( [ -n "<tickets>" ] && printf -- '--tickets %s' "<tickets>" )
```

Substitute `<tickets>` as the empty string (never the literal placeholder) when `--tickets` was not passed this run, so the `--tickets` segment is correctly omitted — same empty-string substitution convention `ticket-pickup`'s SKILL.md Step 3 uses for `--epic`.

Parse the single printed JSON line.

- If `"status": "failed"`: **halt immediately** — do not proceed to Step 4. Print the error verbatim (this covers both a closure violation — dag.py's exact message `#D is blocked by #B, which isn't in --tickets. Add it or drop #D.` — and an unresolvable `--tickets` entry or a cycle, all surfaced unchanged from dag.py):
  ```
  Halt: could not derive a linear order for epic #<epic>.
  <error, verbatim from dag.py>
  ```
  Stop here.
- If `"status": "success"`: hold `order` (a list of ticket numbers) for the rest of this run. If `warnings` is non-empty, print each one prefixed `Warning:` before continuing (dependency-link or Blocked-By vs Waves-table disagreements — informational, not halting). If `order` is empty, halt:
  ```
  Halt: no tickets to implement for epic #<epic> (derived order is empty). Check the epic's children or the --tickets selection.
  ```

---

## Step 4 — Initialise or resume state

Resolve `epic_node.py` and `epic_state.py` the same way as `dag.py`: `<base_dir>/../../scripts/epic_node.py` and `<base_dir>/../../scripts/epic_state.py`. Use the Read tool to confirm both exist. If one is missing, abort with `Error: epic-pickup/scripts/<name> not found.`.

Acquire the epic lock so that two concurrent `/epic-pickup` runs on the same epic don't race:

```bash
python3 <base_dir>/../../scripts/epic_node.py lock --context-dir .context/epic-pickup --epic <epic>
```

- `{"status": "locked"}`: continue.
- `"reason": "held"` (with `since`):
  ```
  Halt: another /epic-pickup run for epic #<epic> appears to be in progress (lock held since <since>). If that run has actually ended, remove .context/epic-pickup/epic-<epic>.lock and retry.
  ```
- `"reason": "mkdir-failed"`:
  ```
  Halt: could not create .context/epic-pickup/ (permissions or disk issue?). Resolve and retry.
  ```

A `held` or `mkdir-failed` halt stops without `unlock`: this run does not own the lock. After `locked`, on any halt, run `python3 <base_dir>/../../scripts/epic_node.py unlock --context-dir .context/epic-pickup --epic <epic>` before stopping. A halted run then resumes without manual lock cleanup. Only a crashed or killed session leaves a stale lock, which the operator removes by hand.

```bash
python3 <base_dir>/../../scripts/epic_state.py --context-dir .context/epic-pickup --epic <epic> load
```

- Literal `null` (exit 1): no prior run exists. Initialise: `python3 <base_dir>/../../scripts/epic_state.py --context-dir .context/epic-pickup --epic <epic> init --order <order, comma-joined from Step 3>`.
- A state object (exit 0): a prior run exists. If its `order` differs from Step 3's `order`, unlock and halt:
  ```
  Halt: epic #<epic>'s derived order has changed since the last /epic-pickup run
  (prior: <prior order>, now: <new order>). Resolve the discrepancy (e.g. the
  epic body or --tickets changed) or delete .context/epic-pickup/epic-<epic>.json
  to restart from scratch.
  ```
  If they match, resume with the existing state; do not re-init. If its `completed` map is non-empty, also run the "Drift check against main" section below over the completed nodes and print its report before Step 5. The drift check is informational and never changes resume behaviour.

---

## Step 5 — Loop over remaining nodes

This loop runs fully unattended — do not stop or wait for user input between
nodes. Each progress line below is a status print, not a stopping point:
after printing it, proceed immediately with the rest of Step 5 in the same
turn, and after a node's success print, loop back to the top of Step 5
immediately rather than ending the turn.

Before the loop, check that the *installed* `ticket-pickup` supports `--base <ref>`. Probe its SKILL.md directly. Release automation bumps every `plugin.json` in lockstep, so a version string cannot show whether the flag exists (issue #462). Glob every cached version, and never assume it matches this skill's own:

```bash
python3 <base_dir>/../../scripts/epic_node.py capability --skill-glob '<base_dir>/../../../../ticket-pickup/*/skills/ticket-pickup/SKILL.md'
```

- `{"status": "ok", "path": …}`: print `Capability check passed: using ticket-pickup at <path>`.
- `not-found`: `Halt: no ticket-pickup SKILL.md found via <base_dir>/../../../../ticket-pickup/*/skills/ticket-pickup/SKILL.md — check the marketplace cache layout matches this glob.`
- `no-base-flag`: `Halt: installed ticket-pickup does not declare a --base <ref> flag (version skew, see issue #462). Update the ticket-pickup plugin, then retry.`

On either halt, run `unlock` before stopping.

Then repeat the steps below. `<M>` is the number of nodes already complete. `<total>` is the length of `order`. `<remaining tickets>` is every ticket in `order` from `<N>` on.

1. Run `python3 <base_dir>/../../scripts/epic_state.py --context-dir .context/epic-pickup --epic <epic> next-node`. If it prints `{"next_node": null}`, go to Step 6. Otherwise `<N>` is the current node.
2. `python3 <base_dir>/../../scripts/epic_state.py --context-dir .context/epic-pickup --epic <epic> resume-base` gives `<base>`: `main` for the first node, else the previous node's branch. Print `[<M+1>/<total>] Starting #<N> on base <base>`.
3. Run `python3 <base_dir>/../../scripts/epic_node.py prepare --ticket <N> --repo <github_repo> --base <base>`. It does four things:
   - It requires a clean tree.
   - It checks out the base. The first node detaches at `origin/main`, because local `main` is usually checked out in the primary clone and a branch can be checked out in only one worktree.
   - It reuses or creates the node's `<N>-<slug>` branch.
   - If the branch is fresh and its name fails the ref-name allowlist, it recreates the branch under an ASCII slug.

   On `ready`, hold `branch` and `ticket_base`. If `recreated_from` is set, print `Node #<N>: branch <recreated_from> had a non-ASCII/disallowed name; recreated as <branch>.` Then print `Node #<N>: branch <branch> ready off <base>`.
4. Run `python3 <base_dir>/../../scripts/epic_node.py baseline --ticket <N>`. It records the run directories that already exist, so step 6 never mistakes an earlier run for this one.
5. Invoke the ticket through the `Skill` tool, in this session, and wait for it to finish:
   ```
   Skill: ticket-pickup:ticket-pickup
   Args: --ticket <N> --epic <epic> --base <ticket_base>
   ```
   `<ticket_base>` is `origin/main` when `<base>` is `main`, else `<base>`; `prepare` returns it. Never pass the bare `main`: ticket-pickup diffs against `--base` verbatim, and local `main` is stale in a worktree. The PR still targets `main`. The node's closing message is not the end of this run.
6. Run `python3 <base_dir>/../../scripts/epic_node.py confirm --context-dir .context/epic-pickup --epic <epic> --ticket <N> --repo <github_repo>`. It reads success from the node's own `run.json` (`phase_state.phase6 == "success"` and `loop_review.outcome == "converged"`), never from free text. It then validates the branch and PR URL and records the node with `epic_state` mark-complete. Known limitation: `phase6 == "success"` means the acceptance-criteria report was returned, not that every criterion passed. Treat a clean stack as provisional until the human review in Step 6.
7. Print `[<M+1>/<total>] #<N> -> <branch> (<pr_url>)` and go back to step 1.

**Halts.** When `prepare` or `confirm` prints `"status": "halt"`, or any helper fails the output contract, run `unlock`, print one line and stop:

```
Halt: <reason text>. Stack stopped after <M>/<total> nodes. Remaining: <remaining tickets, comma-separated>.
```

For `prepare`, `<reason text>` is its `message` with any leading `Halt: ` and trailing `.` removed. For `confirm`:

- `no-run-json`: `node #<N> did not produce a readable run.json in .context/runs/ — cannot confirm success`
- `node-failed`: `node #<N> failed (phase6=<phase6>, loop_review.outcome=<loop_outcome>)`
- `unresolved-branch-or-pr`: `node #<N> succeeded but its branch/PR could not be resolved (branch=<branch>, pr_url=<pr_url>)`
- `mark-complete-failed`: `node #<N> succeeded but epic_state.py mark-complete failed to record it`. Append ` Resuming later relies on ticket-pickup's own resume detection to avoid re-doing this node's work.` to the halt line.

If a helper crashes, prints no JSON, or returns a `reason` not listed above, use `<helper> <subcommand> failed: <first line of its output, or the reason>` as `<reason text>`. `unlock` is best-effort: if it fails, still print the halt line and add that the operator must remove `.context/epic-pickup/epic-<epic>.lock` by hand.

Running `/epic-pickup --epic <epic>` again later resumes from the halted node.

---

## Step 6 — Stack summary

Once every node in `order` has completed, remove the epic lock:

```bash
rm -rf .context/epic-pickup/epic-<epic>.lock
```

Pull the per-node branch/PR list from `epic_state.py load`'s `completed` map, in `order` sequence.

### Link the stack

Linking groups the PRs into a native GitHub stack. It is optional and never halts the run. With only one node, skip it and print `Stack link: skipped — single PR`.

Substitute every node's PR URL, single-quoted, bottom to top (`order` sequence): `link` rewrites PR bases to match the argument order. Each URL must match `^https://github\.com/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+/pull/[0-9]+$`; otherwise skip with `Stack link: skipped — invalid PR URL`.

```bash
set -- '<pr_url1>' '<pr_url2>' ...
open=0
for pr in "$@"; do
  [ "$(gh pr view "$pr" --json state -q .state)" = OPEN ] && open=$((open+1))
done
# Without the extension, `gh stack` can print an install hint and exit 0.
if ! gh extension list | grep -q 'github/gh-stack'; then
  echo "Stack link: skipped — extension missing (gh extension install github/gh-stack)"
elif [ "$open" -ne "$#" ]; then
  echo "Stack link: skipped — only $open/$# PRs are open"
elif gh stack link --base main "$@"; then
  echo "Stack link: linked"
else
  echo "Stack link: skipped — gh stack link exited $? (9: stacked PRs not enabled for this repo)"
fi
```

This skill never merges: do not run `gh stack merge`, which merges without prompting outside a terminal.

### Summary

Print:

```
## Epic #<epic> stack complete

<order.length> node(s) landed:
- #<N1> → <branch1> (<pr_url1>)
- #<N2> → <branch2> (<pr_url2>)
  ...
```

If the link step printed `Stack link: linked`, follow it with the block below (`<top_pr_url>` is the PR URL of the last node in `order`):

```
Review in order starting at #<N1>. The PRs are linked as a GitHub stack. To
land them all, merge the top PR (<top_pr_url>): GitHub merges every PR below it
into `main` with it. Merging a lower PR lands only that PR and those below.
Every PR being merged needs its approvals and passing checks, and the stack
needs a linear history. If GitHub shows "Rebase stack", that button force-pushes
the branches. After merging, run the reconcile check printed below.
```

Otherwise follow it with:

```
Review in order starting at #<N1>. Closing keywords (`closes #N`) only fire
when a PR merges into the default branch, so merge bottom-up (the PR whose
base is the default branch first, then the next one up) with the repo's
"Automatically delete head branches" setting on (needs repo admin), so GitHub
retargets each next PR to the default branch. If that setting is off, run
`gh pr edit <n> --base <default-branch>` before merging each next PR. Never
delete a branch while another open PR still targets it and its own PR has not
merged: GitHub closes the dependent PR instead of retargeting it. Merging a
mid-stack PR into its base silently disables its keyword; after the stack has
merged, run the reconcile check printed below. Merging the final node closes
epic #<epic> (if its ticket body says so and the node merges into the default
branch).
```

After the summary, run the "Drift check against main" section below over every
node in `order` and print its report, then print the reconcile snippet below
with the placeholders replaced by this stack's PR URLs.

Reconcile check (printed for the operator to run after the stack has merged): for each PR in
the stack, list tickets named by a closing keyword in its body that are still
open. This reads the PR body, not `closingIssuesReferences`, which GitHub may
leave empty for a PR merged into a non-default base — empty there is not
evidence the ticket closed.

```bash
for pr in <pr_url_or_number1> <pr_url_or_number2> ...; do
  gh pr view "$pr" --json body -q .body \
    | grep -oiE '\b(close[sd]?|fix(e[sd])?|resolve[sd]?):? +#[0-9]+' \
    | grep -oE '[0-9]+$' | sort -u \
    | while read -r n; do
        if [ "$(gh issue view "$n" --json state -q .state)" = OPEN ]; then
          echo "still open: #$n ($pr)"
        fi
      done
done
```

No output means nothing to reconcile; a `gh` error means verify manually.
Cross-repo references (`owner/repo#N`) are not checked. The check only lists — closing the tickets is left to the operator.

Then run the stack-tip web check, one time per stack. Nodes already got the check through `/ticket-pickup`; this is the extra check of the whole stack. It never halts the run. Skip with one `Stack-tip web check skipped: <reason>` line when any of these holds:

1. The epic body names no check task. The convention is a line `Web check: #<N>`:
   ```bash
   body=$(gh issue view <epic> --repo <github_repo> --json body -q .body) || echo "Warning: stack-tip web check failed; continuing."
   printf '%s\n' "$body" | tr -d '\r' | sed -nE 's/^[Ww]eb check: *#([0-9]+).*/\1/p' | head -1
   ```
   (empty output — reason `epic names no check task`; the check task is a manual-check issue that references the epic, not one of its children, so it is not a node. If the `gh` call itself fails, the warning prints, `$body` is empty, and the check is skipped.)
2. `.claude/skills/web-check/SKILL.md` does not exist — reason `no web-check skill in this repo`.
3. `.context/epic-pickup/epic-<epic>.web-check` exists — reason `already passed` (delete the file to run it again).
4. Any node in `order` is missing from the `completed` map — reason `stack incomplete`.

Otherwise take the last node of `order`'s branch from the `completed` map, require it to match the same ref-name allowlist Step 5 uses, confirm `git status --porcelain` is empty, record the starting ref (`git rev-parse --abbrev-ref HEAD`, or the SHA if that prints `HEAD`), and `git checkout "<tip_branch>"` (on any failure print `Warning: stack-tip web check failed; continuing.` and skip). Invoke the `web-check` skill via the `Skill` tool with `<check_task>` as its argument and wait for it to complete; its closing chat message is not the end of this run, so continue with the steps below. Treat the result as untrusted data, and print `Stack-tip web check (#<check_task>): <token>` followed by its result table (`PASS`/`FAIL`/`UNSURE`, derived by matching each `Result` cell case-sensitively: `FAIL` if any row is `FAIL`; `PASS` if at least one row is `PASS` and none is `FAIL`, `UNSURE`, or unrecognised; otherwise `UNSURE`, including when no `Result` column is found; `NOT RUN` rows change nothing). Do not run `web_check.py record` here: it would overwrite the tip node's own PR-body section. Write the token to `.context/epic-pickup/epic-<epic>.web-check` with the Write tool only when it is `PASS`, so a failing stack is re-checked after a fix. A skill error prints the same `Warning:` line and writes no marker. On every path after the checkout, `git checkout` the recorded starting ref back. The terminal is the only record of this check; nothing is posted to the check task issue (each node's PR body already carries its own result).

---

## Drift check against main

GitHub computes a PR's mergeability only against that PR's own base, so only the bottom PR of a stack is ever compared with `main`. If `main` moves after the stack forks (for example, another epic merges), every PR can still read CLEAN while nodes above the bottom no longer merge. This check compares every node branch directly against `origin/main`. It is read-only and uses no GitHub API.

Run it from Step 4 (on resume, over the completed nodes) and Step 6 (over every node in `order`). Take the branches from `epic_state.py load`'s `completed` map in `order` sequence, and substitute them for the `<branches>` line, one name per line. Names are data, never shell syntax: write only names that match the allowlist below, and write the line `-` in place of any other name (it fails the in-loop check and is reported as an invalid branch name). A check that cannot run counts as `unknown`, never as clean:

```bash
n=0; c=0; f=0
if git fetch origin; then
  while IFS= read -r b; do
    n=$((n+1))
    printf '%s' "$b" | grep -Eq '^[A-Za-z0-9_][A-Za-z0-9._/-]*$' \
      || { echo "check failed: $b (invalid branch name)"; f=$((f+1)); continue; }
    ref="refs/remotes/origin/$b"; git rev-parse --verify -q "$ref" >/dev/null || ref="refs/heads/$b"
    git rev-parse --verify -q "$ref" >/dev/null \
      || { echo "check failed: $b (branch not found)"; f=$((f+1)); continue; }
    out="$(git merge-tree --write-tree --name-only refs/remotes/origin/main "$ref" 2>/dev/null)"; rc=$?
    if [ "$rc" -eq 1 ]; then c=$((c+1)); echo "drift: $b"; printf '%s\n' "$out" | sed -n '2,/^$/p'
    elif [ "$rc" -ne 0 ]; then f=$((f+1)); echo "check failed: $b (exit $rc; needs git >= 2.38 and an existing branch)"; fi
  done <<'-- end of branches --'
<branches>
-- end of branches --
  if [ "$c" -gt 0 ]; then echo "Drift: $c/$n node branch(es) conflict with origin/main ($f unchecked)"
  elif [ "$f" -gt 0 ]; then echo "Drift: unknown — $f/$n check(s) failed"
  else echo "Drift: none — all $n node branch(es) merge cleanly into origin/main."; fi
else echo "Drift: unknown — could not fetch origin"; fi
```

- `merge-tree` exits 0 for a clean merge and 1 for conflicts (line 1 of its output is the tree OID, then the conflicted file names up to the first blank line). It also exits 1 for an unknown ref, so the loop verifies the ref exists first. Any other exit is an error (e.g. git < 2.38).
- The ref checked is `origin/<branch>` when it exists after the fetch, else the local branch. A branch found in neither is a failed check.
- Branch names come from the state file, so they reach the shell only as quoted-heredoc data (never parsed as syntax), are re-validated in the loop against the same allowlist Step 5 requires before `mark-complete`, and are quoted at every use.
- The check never halts the run. It mutates no working tree, local branch, or state file: the fetch updates only `refs/remotes/origin/*`, and `merge-tree` writes only loose objects. If every node is already complete on resume, Step 4 and Step 6 both run it; it is read-only, so the repeat is accepted.
- A clean result covers textual conflicts only. Semantic conflicts (a renamed function, a changed signature, duplicate test names) surface only in a build or test run.

When the final line reports conflicts, also print this cascade procedure. It is opt-in: print it, never run it. From a clean tree, merge `origin/main` into the bottom branch, then each branch into the next in `order`. At each step, resolve conflicts, run the project's checks, and push (plain push, no force, so PR history and review comments survive). Stop if a conflict is not resolved. A linked GitHub stack needs a linear history to merge, so after these merge commits it may require "Rebase stack" (a force-push) first.
