---
name: epic-breakdown
description: Interactive epic design and breakdown — brainstorms a design for an epic, writes it into the epic's body, and creates small, independently deliverable child tickets as native sub-issues with "blocked by" links, ready for /epic-pickup. Use with --epic <N>.
---

## Overview

The human-in-the-loop half of the epic workflow: `/epic-breakdown` designs and
splits the epic with you; `/epic-pickup` then implements it unattended. This
skill is interactive by design (brainstorming asks questions, and the ticket
list needs your sign-off), so don't run it overnight.

Everything it produces is shaped by what the downstream skills actually read:

- `/ticket-pickup` reads **only the ticket body and the epic body** (title +
  body, never comments). So the design goes into the epic body, and every
  ticket must be understandable from its own body plus the epic body.
- `/epic-pickup`'s `dag.py` reads the epic's **native sub-issues** and their
  **"blocked by"** dependencies, using `T<n>` title prefixes as labels.
- `/adversarial-plan-review` halts any plan estimated at **≥ 300 changed
  lines** (tests, docs and config included). A gated ticket gets
  auto-decomposed into sub-issues of the *ticket*, which `/epic-pickup` never
  sees, so tickets must be sized well under the gate.

**Depends on:** `superpowers:brainstorming`, `epic-pickup/scripts/create_tickets.py`, `epic-pickup/scripts/dag.py`.

---

## Step 1 — Parse arguments

| Argument | Type | Effect |
|----------|------|--------|
| `--epic <N>` | required | GitHub issue number for the epic |

If `--epic` is not provided, prompt for it. Accept only a positive integer;
otherwise fail with `Error: epic number must be a positive integer (e.g. --epic 443).`

Resolve `github_repo` with `gh repo view --json nameWithOwner -q .nameWithOwner`.
On failure, abort: `Error: could not infer GitHub repository from git remote.`

Resolve `<scripts_dir>` as `<base_dir>/../../scripts` and confirm
`create_tickets.py` and `dag.py` exist there with the Read tool; if either is
missing, abort (corrupted install).

---

## Step 2 — Read the epic and pre-flight

```bash
gh issue view <epic> --repo "<github_repo>" --json title,body,state,labels
gh api "repos/<github_repo>/issues/<epic>/sub_issues" --jq length
```

- If the epic is closed, halt.
- If it already has sub-issues, halt — this skill only breaks down an epic
  from scratch, and `create_tickets.py` refuses to add to an existing set:
  ```
  Halt: epic #<epic> already has <count> sub-issues. Run /epic-pickup --epic <epic>, or remove/reconcile the existing children by hand first.
  ```
- If the body has `- [ ] #N` / `- [x] #N` checklist lines, halt the same way.
  `dag.py` merges those into the children, so `/epic-pickup` would run them
  alongside the new tickets.

Then explore the codebase areas the epic touches, enough to ground the design
in real files, existing helpers and conventions (CLAUDE.md, READMEs, nearby
code).

---

## Step 3 — Design (brainstorm)

Invoke `superpowers:brainstorming` with the epic's title and body as the idea,
and these overrides to its default flow:

- **Do not** write a design file under `docs/` and **do not** commit anything.
  The design lives in the epic body (Step 4).
- **Do not** invoke `writing-plans` or any implementation skill. The terminal
  state is a design you have validated with the user, returned to this skill.

If an `advisor` tool is available, consult it before settling the approach and
again before finalizing the design; skip silently if it isn't.

The design must cover:
- the approach, plus the alternatives you rejected and why;
- the components and files that change, and the interfaces between them;
- risks and open questions;
- what is out of scope.

Keep it concise. Every `/ticket-pickup` run includes the whole epic body in
its context, so a sprawling design costs tokens on every ticket.

---

## Step 4 — Write the design into the epic body

Keep drafts out of git without touching tracked files (a modified `.gitignore`
would trip `/epic-pickup`'s clean-tree gate):

```bash
mkdir -p .context/epic-breakdown
git check-ignore -q .context/ || printf '\n.context/\n' >> "$(git rev-parse --git-path info/exclude)"
```

Build the new epic body in `.context/epic-breakdown/epic-<epic>-body.md`:

- Keep the existing body. Fill in any empty epic-template fields
  (Goal / objective, Motivation, Success criteria, Out of scope) from the
  design rather than leaving them blank.
- Append a `## Design` section with the design from Step 3. If one already
  exists, replace it.
- GitHub caps an issue body at 65,536 characters. If the body would exceed
  ~60,000, keep a summary in `## Design` and post the full design as an epic
  comment for humans. `/ticket-pickup` won't see that comment.

Show the user the new body and wait for approval. Then run:

```bash
gh issue edit <epic> --repo "<github_repo>" --body-file .context/epic-breakdown/epic-<epic>-body.md
```

---

## Step 5 — Break down into tickets

Draft the tickets against these rules:

1. **Size:** estimated **≤ 200 changed lines**, counting tests, docs and
   config. That leaves margin under the 300-line gate, because estimates
   are noisy. A ticket that can't fit is two tickets.
2. **Independently deliverable:** each ticket merges on its own and leaves
   `main` green. Prefer thin vertical slices over horizontal layers, and
   don't ship dead code that only a later ticket wires up unless the design
   says why.
3. **Real dependencies only:** list a blocker only when the ticket needs the
   blocker's code to exist. Fewer edges keep tickets reorderable and let
   `/epic-pickup --tickets` run subsets. Blockers must come earlier in the list.
4. **Self-contained body:** restate the context the implementer needs, name
   the files/modules to touch, and say what sibling tickets cover (as out of
   scope). Never write "see design comment".
5. **Verifiable acceptance criteria** as `- [ ]` checkboxes. `/ticket-pickup`
   checks them before finishing, so each must be observable (a test passes, a
   command prints X, a file contains Y).
6. **Title:** `T<n> — <imperative summary>`, e.g. `T2 — add retry to sync job`.
   Use plain words for the change's nature (e.g. "breaking change", "auth",
   "schema migration") where true; `/ticket-pickup` picks its plan-review
   profile from keywords in the ticket text.

**Template.** Use the target repo's issue templates. Read
`.github/ISSUE_TEMPLATE/*.yml` from the local checkout (or
`gh api repos/<github_repo>/contents/.github/ISSUE_TEMPLATE` if absent) and
pick the one for implementable work (usually a feature-request or task
template; ask the user if it's ambiguous). Render each body the way GitHub
renders a submitted form: for each `body` field in order (skip `markdown`
fields), `### <attributes.label>`, a blank line, then the value. Use
`_No response_` for empty optional fields. Dropdown values must be one of the
field's `options`. Use the template's `labels`, minus any that don't exist in
the repo (`gh label list --repo "<github_repo>" --json name --limit 500`). If
the repo has no templates, use `### Problem`, `### Proposed solution`,
`### Acceptance criteria` and `### Out of scope` sections.

Write the drafts to `.context/epic-breakdown/epic-<epic>-tickets.json`:

```json
{
  "repo": "<github_repo>",
  "epic": <epic>,
  "tickets": [
    {"key": "T1", "title": "T1 — ...", "body": "...", "labels": ["enhancement"], "blocked_by": []},
    {"key": "T2", "title": "T2 — ...", "body": "...", "labels": ["enhancement"], "blocked_by": ["T1"]}
  ]
}
```

Present a summary table to the user and wait for approval:

| Key | Title | Est. lines | Blocked by | Files |
|-----|-------|-----------|------------|-------|

Point them at the JSON file for the full bodies. Apply any requested changes
to the file and re-present the table. Don't create anything until they approve.

---

## Step 6 — Create the tickets

```bash
python3 <scripts_dir>/create_tickets.py < .context/epic-breakdown/epic-<epic>-tickets.json
```

The script validates the whole payload first, refuses an epic that already has
sub-issues, then creates each issue, attaches it as a sub-issue of the epic,
and adds one "blocked by" link per blocker. It prints one JSON line:

- `"status": "created"`: continue to Step 7.
- `"status": "failed"`: nothing was created. Print the `error`, fix the JSON
  file, and re-run.
- `"status": "partial-failure"`: print the `error` and every entry in
  `issues` (key, number, url). Those issues exist, but the last one may be
  missing its sub-issue or blocker links. **Do not re-run**: the script only
  refuses once a sub-issue is attached, so a re-run can duplicate issues.
  Tell the user to finish the links by hand (or delete *every* created issue
  and re-run), then stop.

---

## Step 7 — Verify `/epic-pickup` can read it

```bash
python3 <scripts_dir>/dag.py --epic <epic> --repo "<github_repo>"
```

On `"status": "success"`, print any `warnings` and the derived `order`. On
failure, print the error verbatim. The tickets exist, but `/epic-pickup` will
halt on this epic until it's fixed.

Finish with a summary: the epic URL, each ticket (`#<number> <title>`) in
derived order with its blockers, and the next command:

```
/epic-pickup --epic <epic>
```
