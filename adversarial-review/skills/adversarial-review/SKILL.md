---
name: adversarial-review
description: Use when the user invokes /adversarial-review or asks to review the current branch changes.
---

## Overview

Thin entry-point shim: parse overrides → init run state → hand off to `review-loop-controller`. Owns no reviewer dispatch, curation, or ledger logic.

## Role and Boundaries

This is a thin shim. Its only jobs are **parse → init → hand off**. Do not perform reviewer dispatch, issue curation, ledger work, or implementer work here. All of that is owned by downstream skills.

**Why these boundaries matter (failure modes if over-reach occurs):**

1. **Performing reviewer dispatch here** — Invoking any reviewer agent or building diff context in the entry-point bypasses the `review-loop-controller`'s round cap enforcement and Phase B ledger reconciliation. The controller cannot enforce re-engagement rules (see `references/iteration-policy.md`) on a round it never initiated.

2. **Wiping `.adversarial-review/` before init** — `init_run.py`'s `init_run()` enforces this unconditionally on every invocation, so it is no longer something the entry-point must remember to do. It matters because stale `ledger.json` or `verdicts-round-N.json` from a prior run would otherwise bleed into the new run's Phase B reconciliation: the controller would treat prior-run closed issues as still-open carry-forwards, producing ghost issues and incorrect convergence evaluation. v1 has no resume-from-crash support, which is why the wipe cannot be conditional.

3. **The `.gitignore` guard** — `init_run()` also enforces this on every invocation rather than relying on the entry-point to remember it. Without it, a user doing `git add .` could accidentally commit intermediate state (reviewer outputs, verdicts, ledger blobs), polluting version history and exposing internal review findings in PRs.

---

## Step 1 — Initialise run state

Run `adversarial-review/scripts/init_run.py`'s `init_run()` with the raw
override text from this invocation (e.g. `--base origin/develop --dry-run`;
empty string if none were passed).

**Working directory contract:** invoke this from the repository root (the
directory containing `.git`) — `init_run()`'s filesystem paths
(`.adversarial-review.yaml`, `.adversarial-review/`, `.gitignore`) resolve
against `repo_root`, which defaults to the process's CWD. If the invoking
session's CWD is not already the repo root, `cd` there first.

**Invocation mechanism:** invoke via the Bash tool as a subprocess, passing
override flags as literal argv tokens —
`python3 <path-to-init_run.py> --base origin/develop --dry-run` (only the
flags actually present in this invocation). Do not build a `python3 -c
"...init_run('<raw override text>')..."` string by interpolating the raw
override text into a quoted Python literal — if that text ever contains a
quote or shell metacharacter, that interpolation is a shell/string injection
risk. `init_run.py`'s `__main__` block forwards `sys.argv` (via `shlex.join`,
safe even for values containing spaces) straight into `init_run()` with no
interpolation — that solves the Python-side re-tokenization, not the whole
invocation path. The Bash tool command string itself still goes through a
shell before `python3` ever sees it, so an override *value* containing shell
metacharacters (`;`, backtick, `$()`, `|`, `&&`) is a separate risk `shlex`
does not cover.

**Concrete quoting rule:** wrap every override *value* (not the flag names)
in single quotes when composing the Bash command string, and if the value
itself contains a single quote, close/escape/reopen it (`'` → `'\''`) rather
than switching to double quotes (double quotes still let the shell expand
`$`, backticks, and `!`). Example — an override value containing a shell
metacharacter, correctly neutralised:

```
--reviewers value is: generalist; rm -rf /
Composed command: python3 <path-to-init_run.py> --reviewers 'generalist; rm -rf /'
```

Single-quoting makes the whole value a literal argv token; the shell never
interprets the `;` inside it. This mirrors how
`review-loop-controller/SKILL.md` passes `repo_root` via an env var rather
than a literal string substitution — same class of injection risk, adapted
here to per-token quoting since override values arrive as discrete flag
arguments rather than one path substitution.

Resolve the script path the same way as other skills in this plugin: the
runtime provides a "Base directory for this skill" line in context. The path
is `<base_dir>/../../scripts/init_run.py`. Use the Read tool to confirm the
file exists before calling it — if missing, this is a corrupted install; stop
with the complete FM-19 abort message:

```
adversarial-review/scripts/init_run.py not found.
This script is required to initialise the run. See adversarial-review/scripts/README.md for setup.
```

`init_run()` performs the full sequence in one call: parses the override
flags below, resolves the base ref (CLI flag > `.adversarial-review.yaml`
`review.base_ref` > `origin/main`), verifies the ref exists locally, wipes
and recreates `.adversarial-review/` (unconditionally — v1 has no
resume-from-crash support, and stale `ledger.json`/`verdicts-round-N.json`
from a prior run would bleed into this run's Phase B reconciliation; v1 also
assumes a single review run at a time per working tree — concurrent
invocations are not supported and may race on this wipe), writes
`.adversarial-review/run.json`, and appends `.adversarial-review/` to
`.gitignore` if not already present (must run on every invocation in case
`.gitignore` was modified or deleted between runs — this directory holds
intermediate JSON blobs that must never enter version history).

| Override | Effect |
|----------|--------|
| `--base <ref>` | Override base ref for this run |
| `--no-comment` | Force `publish_summary=never`; publish status will be `skipped:disabled` |
| `--max-rounds N` | Override round cap |
| `--reviewers a,b,c` | Run a subset of reviewers (e.g. `generalist,security`); names are not validated against the known reviewer registry here — an unknown name is caught later by `review-loop-controller`, which owns that registry |
| `--dry-run` | Inspection-only: no file edits, no publish, stops after first curation |
| `--strict-head` | Turn HEAD drift warning into a hard abort; useful for CI |
| `--post-implementation-review` | Force the post-implementation review pass ON for this run |
| `--no-post-implementation-review` | Force the post-implementation review pass OFF for this run |

Note: `--no-post-implementation-review` disables only the Phase C4 staleness pass;
the Phase D micro-diff pass (post-implementer re-engagement, issue #124) runs
regardless and is not affected by this flag.

A malformed override (an unknown flag, or a bad value like a non-integer
`--max-rounds`) makes `argparse` print its usage message to stderr and exit
the process with status 2 — there is no custom recovery message for this in
v1; the process just stops.

If `init_run()` raises `InitRunError`, its message is the complete FM-1 abort
message — print it verbatim and stop:

```
Base ref '<ref>' not found locally. Run `git fetch origin` then retry, or pass `--base <ref>` to specify a different base.
```

The plugin never auto-fetches. Do not make any network calls to recover from a missing ref.

For any other exception `init_run()` raises (a missing `git` executable, a
permission error writing `.adversarial-review/`, etc.), print the exception's
message and stop — do not attempt automatic recovery or retry. Note that
nothing about `.adversarial-review.yaml` raises: `parse_config()` swallows
YAML parse errors, non-dict top-level values, and read/permission errors
alike, falling back to built-in defaults for every setting and reporting the
cause through `warning` (see below) rather than the exception path.

If the returned config has a non-null `warning`, print it before continuing.
This occurs when both `--post-implementation-review` and
`--no-post-implementation-review` were passed in the same invocation, and/or
when `.adversarial-review.yaml` sets any of `review.min_severity`,
`review.reviewers`, `review.force_round_min_new_lines`, `security.path_globs`,
`architecture.docs`, `architecture.path_globs`, `limits.max_changed_files`,
`limits.max_diff_lines`, or any `models.*` value to an invalid value — or sets
one of those sections to something that is not a mapping, or leaves the file
itself unreadable or not valid YAML. Multiple causes are joined with newlines
into a single `warning` string.

---

## Step 2 — Hand off to review-loop-controller

Invoke the `review-loop-controller` skill. Pass the path to `.adversarial-review/run.json` as the run configuration source.

Do not proceed further in this skill. The controller owns all subsequent logic: context building, reviewer dispatch, meta-critic curation, ledger reconciliation, implementer invocation, convergence evaluation, and publish.
