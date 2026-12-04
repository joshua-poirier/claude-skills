---
name: epic-pickup
description: Sequential, DAG-projected epic implementation — reads an epic, derives its dependency order via dag.py, and drives /ticket-pickup once per node into a single stacked PR chain. Use with --epic <N> [--tickets <csv>].
---

## Overview

Thin orchestrator loop. Reads an epic's children into a dependency DAG — from the epic's native GitHub sub-issues and their "blocked by" dependencies, falling back to `- [ ] #NNN` checklist lines in the epic body and `Blocked By:` lines in child bodies for epics that predate native links — projects it onto one linear order, and runs `ticket-pickup:ticket-pickup` per node sequentially so the epic yields a single stacked PR chain — each ticket's PR based on the previous ticket's branch. Intended for unattended overnight runs.

**Depends on:** `epic-pickup/scripts/dag.py` (T4, #449), `epic-pickup/scripts/epic_state.py` (T5, #447), `ticket-pickup:ticket-pickup`'s `--base <ref>` flag (T6, #444).

This skill re-implements no parsing, linearization, closure-validation, or resume-state logic — all of that lives in `dag.py` and `epic_state.py` and is invoked, not duplicated.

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

Every `python3 <script>` invocation in this skill (`dag.py` in Step 3, `epic_state.py` in Steps 4–5) is expected to print exactly one JSON line and exit 0 or 1 as documented for that call. If a command instead exits non-zero with output that isn't the documented JSON shape, or prints nothing at all, halt:

```
Halt: <script> returned unexpected output (exit <code>): <first 200 chars of output>
```

This applies uniformly to every helper-script call below and is not repeated at each call site. For any `epic_state.py` call (Steps 4–5 — `load`, `init`, `next-node`, `resume-base`, `mark-complete` — all of which run after the epic lock is acquired earlier in Step 4), this halt also removes the lock directory first (`rm -rf .context/epic-pickup/epic-<epic>.lock`), consistent with every other halt path in Steps 4–5 — otherwise a malformed-output halt here would leave the lock stuck, contradicting Step 4's guarantee that a halted run resumes without manual lock cleanup. `dag.py`'s call in Step 3 runs before the lock exists, so no removal applies there.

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

Before doing anything else, acquire a lock for this epic so two concurrent `/epic-pickup` runs on the same epic don't race. `mkdir` is atomic — it fails if the directory already exists. Create the parent directory first (`mkdir -p` on a not-yet-existing `.context/epic-pickup/` would otherwise itself fail and be indistinguishable from "lock already held" once stderr is suppressed):

```bash
mkdir -p .context/epic-pickup
mkdir .context/epic-pickup/epic-<epic>.lock 2>/dev/null
```

On success, record the PID and start time inside it:

```bash
printf 'pid=%s\nstarted=%s\n' "$$" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > .context/epic-pickup/epic-<epic>.lock/info
```

If `mkdir` failed, halt. Distinguish the two possible causes by checking whether the lock directory now exists: if it does, another run holds it — read `<timestamp>` from its `info` file:

```
Halt: another /epic-pickup run for epic #<epic> appears to be in progress (lock held since <timestamp>). If that run has actually ended, remove .context/epic-pickup/epic-<epic>.lock and retry.
```

If the lock directory still doesn't exist (the `mkdir -p` above itself failed — e.g. a permissions problem), halt instead with:

```
Halt: could not create .context/epic-pickup/ (permissions or disk issue?). Resolve and retry.
```

Remove the lock directory (`rm -rf .context/epic-pickup/epic-<epic>.lock`) on normal completion (Step 6) and on every halt path in Step 5, so a halted run can be resumed without manual lock cleanup — only a genuinely crashed/killed session leaves a stale lock requiring manual removal.

Resolve `epic_state.py`'s absolute path the same way: `<base_dir>/../../scripts/epic_state.py`. Use the Read tool to confirm it exists — if missing, remove the lock directory (`rm -rf .context/epic-pickup/epic-<epic>.lock`) and abort with `Error: epic-pickup/scripts/epic_state.py not found.`

```bash
python3 <epic_state_path> --context-dir .context/epic-pickup --epic <epic> load
```

- If this prints literal `null` (exit 1) — `epic_state.py load`'s actual documented behavior when no state file exists yet (not the `{"error": ...}` shape that other subcommands use, which `load` never reaches): no prior run exists. Initialise fresh:
  ```bash
  python3 <epic_state_path> --context-dir .context/epic-pickup --epic <epic> init --order <order, comma-joined from Step 3>
  ```
- Otherwise (exit 0, a state object): a prior run exists for this epic. Compare its `order` field to Step 3's freshly-derived `order`. If they differ, this is a genuine ambiguity — the epic's dependency structure or `--tickets` selection changed since the last run — remove the lock directory (`rm -rf .context/epic-pickup/epic-<epic>.lock`) and halt:
  ```
  Halt: epic #<epic>'s derived order has changed since the last /epic-pickup run
  (prior: <prior order>, now: <new order>). Resolve the discrepancy (e.g. the
  epic body or --tickets changed) or delete .context/epic-pickup/epic-<epic>.json
  to restart from scratch.
  ```
  If they match, resume: reuse the existing state as-is (do not re-init). If its `completed` map is non-empty, also run the "Drift check against main" section below over the completed nodes and print its report before continuing to Step 5. It is informational and never changes resume behaviour.

---

## Step 5 — Loop over remaining nodes

This loop runs fully unattended — do not stop or wait for user input between
nodes. Each progress line below is a status print, not a stopping point:
after printing it, proceed immediately with the rest of Step 5 in the same
turn, and after a node's success print, loop back to the top of Step 5
immediately rather than ending the turn.

Before the loop begins, verify the *installed* `ticket-pickup` skill actually
supports the `--base <ref>` flag this skill's `Depends on:` line requires.
Do not trust `ticket-pickup`'s `plugin.json` version string for this: this
repo's release automation (`pyproject.toml`'s `[tool.semantic_release]`)
bumps every `*/.claude-plugin/plugin.json` in lockstep on each release, so a
flag added to `ticket-pickup` without an intervening release leaves its
version string unchanged whether or not the flag exists — comparing version
numbers can never distinguish the two (issue #462).

Instead, probe the installed copy's own declared flags directly. `epic-pickup`
and `ticket-pickup` are installed as sibling plugins under the same
marketplace cache root — the same `<base_dir>` this skill already uses to
resolve its own scripts (`dag.py`, `epic_state.py`) also reaches that shared
root, four levels up:

```bash
TICKET_PICKUP_SKILL="$(ls -d <base_dir>/../../../../ticket-pickup/*/skills/ticket-pickup/SKILL.md 2>/dev/null | sort -V | tail -1)"
```

Do not assume the matched version segment equals this skill's own — that
assumption is exactly the failure mode being guarded against here, since a
stale local plugin cache can leave `ticket-pickup` pinned to an older actual
install than its advertised version implies. `sort -V` over the glob picks
the highest cached version regardless of which one that turns out to be.

If `$TICKET_PICKUP_SKILL` is empty, the glob above found no ticket-pickup
install at the expected sibling path — halt before starting any node, naming
the attempted glob so the operator can see epic-pickup's own path arithmetic
failed rather than assuming ticket-pickup itself is broken:

```bash
if [ -z "$TICKET_PICKUP_SKILL" ]; then
  echo "Halt: no ticket-pickup SKILL.md found via <base_dir>/../../../../ticket-pickup/*/skills/ticket-pickup/SKILL.md — check the marketplace cache layout matches this glob."
  rm -rf .context/epic-pickup/epic-<epic>.lock
  exit 1
fi
```

If it was found but doesn't contain the literal declared flag `--base <ref>`,
halt before starting any node with the separate version-skew message:

```bash
# NOTE: the literal substring '--base <ref>' is a load-bearing cross-plugin
# contract checked here -- a rewording of ticket-pickup's flag description
# must stay in sync with this grep.
grep -q -- '--base <ref>' "$TICKET_PICKUP_SKILL" || {
  echo "Halt: installed ticket-pickup does not declare a --base <ref> flag (version skew, see issue #462). Update the ticket-pickup plugin, then retry."
  rm -rf .context/epic-pickup/epic-<epic>.lock
  exit 1
}
echo "Capability check passed: using ticket-pickup at $TICKET_PICKUP_SKILL"
```

Repeat:

```bash
python3 <epic_state_path> --context-dir .context/epic-pickup --epic <epic> next-node
```

- If `{"next_node": null}`: every node has completed. Proceed to Step 6 (stack summary).
- Otherwise, `{"next_node": <N>}` — this is the current node.

Determine the base branch:

```bash
python3 <epic_state_path> --context-dir .context/epic-pickup --epic <epic> resume-base
```

This prints `{"ticket": <N>, "base": "<branch-or-main>"}` (`"main"` for the first node, or the previous node's recorded branch).

Print progress:

```
[<M+1>/<total>] Starting #<N> on base <base>
```

(`<M>` is the count of nodes already recorded complete in `epic_state.py`'s state before this node; `<total>` is the full `order` length — same `<M>`/`<total>` convention as the halt messages below. `<remaining tickets>`, used in those same halt messages, is every ticket in `order` from this node onward, inclusive of the failed one.)

Before checking out the base branch, confirm the working tree is clean:

```bash
git status --porcelain
```

If this prints anything, halt — do not check out over uncommitted changes (also remove the lock directory: `rm -rf .context/epic-pickup/epic-<epic>.lock`):

```
Halt: working tree is not clean (dirty paths: <paths, comma-separated, from git status --porcelain>). Stack stopped after <M>/<total> nodes. Remaining: <remaining tickets, comma-separated>.
```

If `<base>` is `"main"` (this is the first node), fetch and detach at `origin/main`'s tip. Do not check out local `main`. Git lets a branch be checked out in only one worktree, and `main` is usually checked out in the primary clone, so `git checkout main` fails in every other worktree (Conductor workspaces included). Local `main` is not needed anyway: `gh issue develop --base main` below creates the node branch from the remote `main`, and the detached HEAD ends when that branch is checked out:

```bash
git fetch origin main
git checkout --detach origin/main
```

For every subsequent node, `<base>` is the previous node's own just-created local branch — no fetch is needed; check it out directly:

```bash
git checkout "<base>"
```

Either way, if the checkout (or, for the first node, the fetch) fails, halt — the base branch is missing or unreachable (also remove the lock directory: `rm -rf .context/epic-pickup/epic-<epic>.lock`):

```
Halt: could not check out base branch <base> for node #<N> (git checkout/fetch failed). Stack stopped after <M>/<total> nodes. Remaining: <remaining tickets, comma-separated>.
```

`<base>` is now checked out, but nothing has created this node's own branch yet —
`ticket-pickup` → `subagent-driven-development` → `finishing-a-development-branch`
never creates a branch itself; `finishing-a-development-branch` only pushes
whatever branch is already checked out when it runs. Left alone, the node's
commits would land directly on `<base>`, collapsing the stack onto one branch.
Create and check out the node's branch now, using `gh`'s own linked-branch
feature — the same `<ticket>-<title-slug>` convention already used throughout
this repo — rather than reimplementing title slugification here:

Check whether a branch is already linked to #<N> from a prior halted attempt
first — this link persists across resumes, so retrying `gh issue develop`
against an already-linked issue fails identically every time without this
check, permanently stalling the epic on every future resume:

```bash
LINKED="$(gh issue develop "<N>" --repo "<github_repo>" --list 2>/dev/null | cut -f1)"
EXISTING_BRANCH="$(printf '%s\n' "$LINKED" | LC_ALL=C grep -E -m1 '^[A-Za-z0-9_][A-Za-z0-9._/-]*$' || printf '%s\n' "$LINKED" | head -1)"
# Prefers the first linked branch that passes the ref-name allowlist, so a resume after the
# recreate below picks the valid branch rather than the abandoned bad one. With none valid it
# falls back to the first linked branch; the check below then recreates it if fresh or halts
# if it carries work.
if [ -n "$EXISTING_BRANCH" ]; then
  # ponytail: doesn't verify the existing branch's base -- gh issue develop
  # --list doesn't expose it; the halt message below asks the operator to
  # confirm manually rather than guessing.
  git checkout "$EXISTING_BRANCH" || {
    echo "Halt: branch $EXISTING_BRANCH is already linked to #<N> from a prior attempt but could not be checked out. Verify it targets <base>; if not, unlink it (gh issue develop \"<N>\" --repo \"<github_repo>\" --remove-branch \"$EXISTING_BRANCH\") or delete it, then retry."
    rm -rf .context/epic-pickup/epic-<epic>.lock
    exit 1
  }
else
  gh issue develop "<N>" --repo "<github_repo>" --base "<base>" --checkout || {
    echo "Halt: could not create/checkout a branch for node #<N> off <base> (\`gh issue develop\` failed). Stack stopped after <M>/<total> nodes. Remaining: <remaining tickets, comma-separated>."
    rm -rf .context/epic-pickup/epic-<epic>.lock
    exit 1
  }
fi
```

Confirm the resulting branch actually matches the expected `<N>-<title-slug>`
convention before proceeding — `gh` producing something unexpected (e.g. a
differently-named linked branch) should halt here rather than silently
invoking ticket-pickup on the wrong branch:

```bash
case "$(git branch --show-current)" in
  <N>-*) ;;
  *)
    echo "Halt: checked-out branch $(git branch --show-current) does not match the expected <N>-<title-slug> convention for node #<N>. Stack stopped after <M>/<total> nodes. Remaining: <remaining tickets, comma-separated>."
    rm -rf .context/epic-pickup/epic-<epic>.lock
    exit 1
    ;;
esac
```

Then apply the ref-name allowlist to that branch now, before `ticket-pickup` runs.
`gh issue develop` derives the branch name from the issue title, and a title with
non-ASCII characters (e.g. `→`) yields a name that passes the `<N>-*` check above
but fails the allowlist — which the check before `mark-complete` below would
otherwise only catch after the node has finished and opened its PR. `LC_ALL=C`
makes the bracket class byte-based so non-ASCII bytes fail it.

If the name fails and the branch is fresh (`git rev-list --count` of
`<base_ref>..$BAD` is `0`; `<base_ref>` is `origin/main` when `<base>` is `main`,
else `<base>`), recreate it with an explicit ASCII slug instead of halting. If it
already has commits (a resume of a node that ran under the bad name), halt
instead — the work and any PR live on that branch. **Renaming a PR's head branch
closes the PR**, so never rename it; recreate it:

```bash
BAD="$(git branch --show-current)"
if ! printf '%s' "$BAD" | LC_ALL=C grep -Eq '^[A-Za-z0-9_][A-Za-z0-9._/-]*$'; then
  BASE_REF="<base>"; [ "<base>" = main ] && BASE_REF="origin/main"
  if [ "$(git rev-list --count "$BASE_REF..$BAD" 2>/dev/null || echo 1)" != 0 ]; then
    echo "Halt: branch $BAD for node #<N> fails the ref-name allowlist ^[A-Za-z0-9_][A-Za-z0-9._/-]*\$ but already has commits, so it was not recreated. Do not rename it — renaming a PR's head branch closes the PR. Recreate the branch under an ASCII name and open a replacement PR. Stack stopped after <M>/<total> nodes. Remaining: <remaining tickets, comma-separated>."
    rm -rf .context/epic-pickup/epic-<epic>.lock
    exit 1
  fi
  TITLE="$(gh issue view "<N>" --repo "<github_repo>" --json title -q .title)"
  SLUG="$(printf '%s' "$TITLE" | LC_ALL=C tr 'A-Z' 'a-z' | LC_ALL=C sed 's/[^a-z0-9]\{1,\}/-/g; s/^-//; s/-$//' | cut -c1-50 | sed 's/-$//')"
  NAME="<N>-${SLUG:-node}"
  if gh issue develop "<N>" --repo "<github_repo>" --name "$NAME" --base "<base>" --checkout \
    && printf '%s' "$NAME" | LC_ALL=C grep -Eq '^[A-Za-z0-9_][A-Za-z0-9._/-]*$' \
    && [ "$(git branch --show-current)" = "$NAME" ]; then
    echo "Node #<N>: branch $BAD had a non-ASCII/disallowed name; recreated as $NAME ($BAD stays linked/on the remote, not deleted)."
  else
    echo "Halt: could not recreate branch $BAD for node #<N> as $NAME (gh issue view/develop failed, or $NAME already exists or is invalid). The working tree may still be on $BAD; $BAD stays linked/on the remote (not deleted). Recover manually: gh issue develop \"<N>\" --repo \"<github_repo>\" --name \"<N>-<ascii-slug>\" --base \"<base>\" --checkout. Do not rename $BAD — renaming a PR's head branch closes the PR. Stack stopped after <M>/<total> nodes. Remaining: <remaining tickets, comma-separated>."
    rm -rf .context/epic-pickup/epic-<epic>.lock
    exit 1
  fi
fi
echo "Node #<N>: branch $(git branch --show-current) ready off <base>"
```

The slug is `[a-z0-9-]`, at most 50 characters with no leading or trailing `-`, or
the literal `node` when the title has no ASCII letters or digits — so `$NAME`
is safe to interpolate. The allowlist check before `mark-complete` below stays as
a backstop.

Before invoking the ticket, capture the current set of run directories for this ticket number as a baseline — this guards against a stale `run.json` from an unrelated earlier invocation being mistaken for this node's result if the Skill-tool call below fails before creating a new run dir:

```bash
ls -1d .context/runs/*-ticket-<N>-* 2>/dev/null | sort > .context/epic-pickup/baseline-<N>
```

Invoke the ticket via the `Skill` tool (not a shell subprocess — this runs in the current session, same as any other skill invocation):

```
Skill: ticket-pickup:ticket-pickup
Args: --ticket <N> --epic <epic> --base <ticket_base>
```

`<ticket_base>` is `origin/main` when `<base>` is `main` (the first node), else `<base>`. Never pass the bare `main`: ticket-pickup diffs against `--base` verbatim, and local `main` is stale in a worktree (it is checked out in the primary clone and `git fetch` does not update it). The PR still targets `main`; ticket-pickup's PR step already handles the `origin/main` default.

Wait for it to complete before continuing.

**Confirm success from the node's own `run.json`** — never by parsing free text output. Find the most recent run directory for this ticket that did NOT exist in the baseline captured above (a directory already present before the Skill-tool call is stale evidence from a prior, unrelated invocation and must not be accepted):

```bash
comm -13 .context/epic-pickup/baseline-<N> <(ls -1d .context/runs/*-ticket-<N>-* 2>/dev/null | sort) | sort -r | head -1
```

(Run directory names are `<UTC-timestamp>-ticket-<N>-<pid>` — lexicographic sort on the timestamp-prefixed name is chronological, so the first line after a reverse sort is the most recent among the newly-created directories.)

If no new directory appears (this command prints nothing), or `run.json` inside it is missing/unreadable, halt (run-state tracking is best-effort in `ticket-pickup`, so its total absence — as opposed to a readable-but-failed record — is itself the halt condition here; also remove the lock directory: `rm -rf .context/epic-pickup/epic-<epic>.lock`):

```
Halt: node #<N> did not produce a readable run.json in .context/runs/ — cannot confirm success. Stack stopped after <M>/<total> nodes. Remaining: <remaining tickets, comma-separated>.
```

Otherwise read it:

```bash
jq '{phase6: .phase_state.phase6, loop_outcome: .loop_review.outcome}' <run_dir>/run.json
```

Known limitation: `phase_state.phase6 == "success"` means ticket-pickup's Phase 6 acceptance-criteria sub-agent *dispatched and returned a report* — not that every acceptance criterion in that report actually passed (ticket-pickup records `phase6` success whenever the dispatch itself completes, regardless of the report's contents). This gate is therefore necessary but not sufficient; a node whose report lists failed criteria can still read as `phase6="success"` here. Catching that would require parsing the acceptance-criteria report's free text, which this skill deliberately does not do (see "Confirm success from the node's own `run.json`" above). Treat a clean stack as provisional pending the human review pass in Step 6's "Morning workflow."

- If `phase6 == "success"` AND `loop_outcome == "converged"`: this node succeeded. Continue below.
- Otherwise (any other value, including `null` for either field): **halt** — do not advance to the next node (also remove the lock directory: `rm -rf .context/epic-pickup/epic-<epic>.lock`):
  ```
  Halt: node #<N> failed (phase6=<phase6 value>, loop_review.outcome=<loop_outcome value>). Stack stopped after <M>/<total> nodes. Remaining: <remaining tickets, comma-separated>.
  ```
  Stop here — re-invoking `/epic-pickup --epic <epic>` later resumes from this exact node (`ticket-pickup`'s own branch-keyed resume composes for free, per epic #443's Failure Policy).

On success, gather the branch and PR:

```bash
git branch --show-current   # → <branch>
gh pr view --json url -q .url   # → <pr_url>
```

Validate both before recording: `<branch>` must be non-empty, not `HEAD` (a detached HEAD means the checkout didn't land on a real branch), and match `^[A-Za-z0-9_][A-Za-z0-9._/-]*$` — the same ref-name allowlist `ticket-pickup`'s SKILL.md uses for `<ref>`/`<pr_base>` before shell use. This matters beyond this call site: `<branch>` is what `mark-complete` stores, and every subsequent node reads it back verbatim as `<base>` via `resume-base` and passes it straight into `git checkout "<base>"` — double-quoting alone does not stop `$(...)`/backtick command substitution, so an unvalidated branch name is a live shell-injection sink twice, not once. `<pr_url>` must be non-empty and match a `github.com` PR URL pattern (e.g. `^https://github\.com/.+/pull/[0-9]+$`). If any check fails, halt (also remove the lock directory: `rm -rf .context/epic-pickup/epic-<epic>.lock`):

```
Halt: node #<N> succeeded but its branch/PR could not be resolved (branch=<branch>, pr_url=<pr_url>). Stack stopped after <M>/<total> nodes. Remaining: <remaining tickets, comma-separated>.
```

Otherwise, record it:

```bash
python3 <epic_state_path> --context-dir .context/epic-pickup --epic <epic> mark-complete --ticket <N> --branch "<branch>" --pr-url "<pr_url>"
```

Check `mark-complete`'s exit code. If it fails, halt immediately — do not loop back to the top of Step 5 (also remove the lock directory: `rm -rf .context/epic-pickup/epic-<epic>.lock`):

```
Halt: node #<N> succeeded but epic_state.py mark-complete failed to record it. Stack stopped after <M>/<total> nodes. Remaining: <remaining tickets, comma-separated>. Resuming later relies on ticket-pickup's own resume detection to avoid re-doing this node's work.
```

On success of `mark-complete`, print progress:

```
[<M+1>/<total>] #<N> -> <branch> (<pr_url>)
```

Loop back to the top of Step 5.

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
