---
name: context-builder
description: Use when starting each review round to build the normalized diff payload before reviewer dispatch.
---

## Overview

Builds the structured diff payload for a single review round: parses the git diff, enforces size limits, discovers architecture docs, derives the scope map, and resolves security globs. Called once per round by `review-loop-controller` before any reviewer is dispatched.

## Step 1 — Read config

Read `.adversarial-review/run.json` to get `base_ref` and `current_round` (which becomes the `round` field in the returned `diff_payload`).

Resolve the script path the same way as other steps in this skill:
`<base_dir>/../../scripts/parse_config.py`. Use the Read tool to confirm the
file exists before calling it — if missing, this is a corrupted install; stop
with:

```
adversarial-review/scripts/parse_config.py not found.
This script is required to read .adversarial-review.yaml. See adversarial-review/scripts/README.md for setup.
```

Obtain `<repo_root>` here — every later step that needs it (4a, 6a, 6c, 9f,
9h) reuses this value rather than re-running the command — and call the script,
which prints the full resolved config as JSON on stdout. Also extract `mode`
from the same `run.json` object; Step 9f reuses it to force autofix off in
dry-run runs. Replace `<base_dir>` with the "Base directory for this skill"
path from your runtime context header:

```bash
repo_root=$(git rev-parse --show-toplevel) || exit 1
config=$(python3 "<base_dir>/../../scripts/parse_config.py" "$repo_root")
```

If this command exits non-zero, prints nothing, **or `repo_root` came back
empty**, stop and report `Error: parse_config subprocess failed: <error>` — do
NOT fall back to hand-reading the YAML or to assumed defaults, since a config
the operator did set would then be silently discarded. An empty `repo_root`
matters specifically because the script would resolve `.adversarial-review.yaml`
against the process's cwd instead, print a full set of defaults, and exit `0` —
a silent discard that the non-zero-exit check alone would not catch.

Parse the JSON and do not read or interpret `.adversarial-review.yaml`
directly — the script fails closed to the built-in defaults below per-key, on
a missing file, an unreadable file, a parse error, or a wrong-typed value:

| Field on the returned dict | Default when absent/invalid |
|-----|---------|
| `limits.max_changed_files` | `100` |
| `limits.max_diff_lines` | `3000` |
| `security_path_globs` | `["**/auth/**", "**/authn/**", "**/authz/**", "**/crypto/**", "**/secrets/**"]` |
| `architecture.docs` | `["docs/architecture/**", "docs/adr/**", "docs/solutions-evaluation/**"]` |
| `architecture.path_globs` | `[]` (scope map is derived purely from architecture doc content when this is empty) |

Keep the parsed config in scope for the rest of this skill — Step 7 uses
`architecture.path_globs` and `architecture.docs`, Step 8 uses
`security_path_globs`.

Do not print `config_warnings` here. The entry-point and `review-loop-controller`
pre-flight both already print them before this skill runs on round 1, and the
config cannot change mid-run, so a third copy every round is pure noise.

## Step 2 — Run git diff

```bash
git diff <base_ref>
```

If the output is empty, report:

```
Nothing to review — diff against '<base_ref>' is empty.
```

and stop. Do not proceed to any further step.

## Step 3 — Deletion integrity check

After obtaining a non-empty diff, use `adversarial-review/scripts/check_deletion_integrity.py` `check_deletion_integrity(base_ref)` to verify that every file the diff marks as deleted is actually absent from the index. A merge with the base branch can silently restore deleted files with no conflict markers, causing the diff to look correct while the index is not.

The helper runs:

```bash
git diff <base_ref> --diff-filter=D --name-only
```

Then for each path in that output:

```bash
git ls-files -- <path>
```

The `--` end-of-options marker prevents paths beginning with `-` from being interpreted as git options. If the command returns the path (non-empty output), the file has been restored by a merge and is not actually deleted.

**If any paths are present in the index**, abort immediately per FM-14:

```
Warning: the following files are shown as deleted in the diff but are present
in the index (likely restored by a merge with the base branch):
  - <path1>
  - <path2>
Run `git rm <path>` for each and commit before re-running the review.
```

Do not dispatch any reviewer. This is a hard gate — reviewing stale state produces misleading results.

**If all paths are confirmed absent**, continue normally to Step 4.

## Step 4 — Parse the diff

**Before calling `parse_diff()`**, verify the script exists at its absolute path.

When this skill runs, the runtime provides a "Base directory for this skill" line in context (e.g., `Base directory for this skill: /path/to/skills/context-builder`). Resolve the script path as:

```
<base_dir>/../../scripts/normalize_diff.py
```

Use the Read tool on that absolute path to confirm the file exists. Do NOT fall back to a relative path or attempt to locate the script relative to the repository under review.

If the file is **not found**, stop immediately per FM-16:

```
adversarial-review/scripts/normalize_diff.py not found.
This script is required to parse the diff. See adversarial-review/scripts/README.md for setup.
```

Do NOT fall back to manual diff assembly. Do not dispatch any reviewer.

If the file **is found**, call `parse_diff()` using that absolute path to parse raw diff text into the structured payload:

```json
{
  "base_ref": "origin/main",
  "round": 1,
  "files": [
    { "path": "src/foo.py", "side": "new", "hunks": [{ "start_line": 10, "end_line": 14, "content": [...] }], "renamed_from": null }
  ]
}
```

Each `FileEntry` in `files` includes a `renamed_from` field. When a file was renamed, `path` is the new filename and `renamed_from` is the old filename. For all other files, `renamed_from` is `null`. `path` is always the canonical identifier for the file — reviewers MUST use `path` (not `renamed_from`) as `location.file` in any findings. `renamed_from` is informational context only and may be referenced in a finding's `explanation` to help readers understand the change.

## Step 4a — Verify diff capture against the working tree

The parsed payload's new-side content must match the actual working-tree files. A large diff or a transient parse/transcription error during capture can produce a *phantom* payload — content that is not in the tree — which wastes an entire review round because the meta-critic discards every phantom-based finding after reviewers have already spent their budget (FM-17 in `adversarial-review/references/failure-modes.md`). Detect this **before dispatching any reviewer**.

Resolve the script path the same way as Step 4:

```
<base_dir>/../../scripts/verify_diff_capture.py
```

Use the Read tool to confirm the file exists at that path. If it is **not found**, abort immediately — `verify_diff_capture.py` is committed by Task 1 in the same controlled scripts directory as `normalize_diff.py` (absent == corrupted install), consistent with how those scripts are treated:

```
[diff-capture-verify] fatal: verify_diff_capture.py not found at <path> — aborting (install may be incomplete). Re-clone or restore the scripts directory.
```

Do NOT skip silently: a missing script means the FM-17 gate is entirely disabled, which re-opens #214 with no protection and only an easily-missed log line.

Reuse `<repo_root>` (the repository being reviewed) from Step 1; if it is not already set for any reason, resolve it now via `git rev-parse --show-toplevel`. Pass it as `repo_root` so the helper resolves repo-relative paths independently of the current working directory. If found, call `verify_diff_capture(diff_payload, repo_root=<repo_root>)` from that script, passing the repository root directory so the helper can resolve repo-relative file paths without CWD-sensitivity. It reads each new-side file from disk and compares it (trailing-whitespace-stripped, preserving leading indentation) against the recorded hunk content, returning a list of divergence records — empty when the capture is faithful. Deleted files (`side: "old"`) and content-less entries (e.g. binary adds) are skipped automatically. Unreadable or binary files are skipped rather than flagged as divergences.

**File-count cross-check (silent trailing-file truncation):** Before calling `verify_diff_capture`, also run:

```bash
git diff --name-only <base_ref>
```

Compare the line count of that output against `len(diff_payload["files"])`. Both counts include deletions and follow the same one-entry-per-file rule (renames produce one entry, not two), so they should match exactly. If the captured payload contains fewer files than `git diff --name-only` reports, truncation silently dropped trailing files — `verify_diff_capture` cannot catch this shape because it only checks files that *are* present in the payload. In that case, treat it as an immediate-recapture trigger (run the recapture-once path below); if the mismatch persists after recapture, abort per FM-17 with a `reason: file-count-mismatch` detail: `diff captures N file(s) but git diff --name-only reports M`.

Note: if `git diff --name-only` also truncates (same size issue), the counts may match with a silent miss — this is an accepted limitation covered by FM-3 size limits.

**If the list is non-empty, recapture once:**

Note: if corruption is deterministic (diff too large for the context window, reproducible parse bug), the recapture will produce the same divergent payload — the retry is a low-cost probe for *transient* corruption only. The FM-3 size gate (Step 5) fires after Step 4a, so a diff near `limits.max_diff_lines` can hit this retry even when size is the structural cause.

1. Re-run `git diff <base_ref>` via a fresh Bash invocation (Step 2), re-run `parse_diff()` (Step 4), and call `verify_diff_capture(diff_payload, repo_root=<repo_root>)` again on the fresh payload. A fresh Bash call gives the LLM a new context slice and avoids reusing the already-captured (possibly truncated) text.
2. If the second result is **empty**, continue to Step 5 using the recaptured payload.
3. If the second result is **still non-empty**, abort immediately per FM-17 — do NOT dispatch any reviewer:

```
Diff capture is unreliable: the parsed diff does not match the working tree for the following file(s):
  - <path1>: <reason> — <detail>
  - <path2>: <reason> — <detail>
If the diverging file(s) are large, reduce `limits.max_diff_lines` in `.adversarial-review.yaml` or split the branch into smaller PRs — deterministic size-driven truncation will recur on every run. Otherwise, re-run /adversarial-review once to retry a transient capture error.
```

List one line per divergence record (its `path`, `reason`, and `detail`). Do NOT fall back to handing the phantom payload to reviewers. This is a hard gate, like Steps 3 and 4.

**If the list is empty**, continue to Step 5 normally.

## Step 5 — Enforce size limits

Count `len(payload["files"])` and total lines across all hunk `content` arrays.

If either count exceeds the configured limit, fail fast per `adversarial-review/references/failure-modes.md` FM-3 — **before dispatching any reviewer**:

```
Diff too large: <N> files / <M> lines (limits: max_changed_files=<max_files>, max_diff_lines=<max_lines>). Reduce scope or increase limits in `.adversarial-review.yaml`.
```

Replace `<N>`, `<M>`, `<max_files>`, and `<max_lines>` with the actual counts and effective configured limits.

## Step 5b — Detect IaC files

Determine whether the diff contains Infrastructure as Code files.

Resolve the script path the same way as Step 4:

```
<base_dir>/../../scripts/detect_iac.py
```

Use the Read tool to confirm the file exists at that path. If not found, set `iac_detected = false` and continue — IaC detection is enrichment only, not a hard gate.

If found, call `detect_iac(diff_payload)` from that script. Store the boolean result as `iac_detected`.

Also call `detect_iac_prompt_modified(diff_payload)` from the same script — same file-existence check as above; if the script was not found, set both `iac_detected = false` and `iac_prompt_modified = false` and continue. Store the boolean result as `iac_prompt_modified`. This is `true` only when the diff touches `adversarial-review/agents/reviewer-iac.md` exactly, or renames a file away from that path (never its sibling `reviewer-iac-ci.md`, which is a distinct reviewer). It lets `review-loop-controller` dispatch `reviewer-iac` in a prompt-content review mode even when no Terraform/Pulumi/CloudFormation file is present, so a change to the reviewer's own AWS IAM guidance gets checked for technical accuracy (issue #196).

Files that trigger `iac_detected = true`:
- Any file with extension `.tf`, `.tfvars`, or `.tf.json` (Terraform)
- Any file named `pulumi.yaml` or `Pulumi.yaml` (Pulumi project file, at any directory depth), or matching `Pulumi.<stack>.yaml` (Pulumi stack config)
- Any `.yaml`, `.yml`, or `.json` file whose hunk content contains `AWSTemplateFormatVersion`, `Type: AWS::` (YAML), or `"Type": "AWS::` (JSON) (CloudFormation)

Next, resolve:

```
<base_dir>/../../scripts/detect_prompt_modified.py
```

Use the Read tool to confirm the file exists. If not found, set `prompt_modified_reviewers = []` and continue — enrichment only, not a hard gate.

Call `detect_prompt_modified(diff_payload, AGENT_PROMPT_PATHS)` once, with the **full** seven-key map (importing `AGENT_PROMPT_PATHS` from the same script). Call the sorted result `modified_prompt_names`. Two separate values are derived from it — a narrow dispatch signal and a wider structural-check candidate set:

- `prompt_modified_reviewers` = the members of `modified_prompt_names` that are in `{"generalist", "security", "architecture", "iac", "iac_ci"}`. This is the dispatch signal consumed downstream by `review-loop-controller/SKILL.md` Step A3, and it is always a subset of those five. `meta_critic` must be excluded because nothing downstream reads it — meta-critic's self-check reads `diff.files[]` directly, it needs no membership signal — and `post_apply_generalist` must be excluded because it is never dispatched against the main PR diff at all (its `review_mode` flag is computed separately in Phase C4 against the implementer's fix-diff). Including either would put a name in a dispatch-gating list that has no dispatch to gate. This generalizes `iac_prompt_modified` (issue #196) to five of the seven agent prompt files (issue #302).
- `defense_check_names` = **all** of `modified_prompt_names`, including `meta_critic` and `post_apply_generalist`. Deliberately wider than the dispatch signal: whether a prompt file's self-defense text survived a diff is a content question about the file, entirely independent of whether that agent is dispatched this round. For `post_apply_generalist` this is the *only* main-round coverage that exists — a PR that strips its defense text with no later implementer round re-touching the file is invisible to both Phase C4 and Phase D, which compute against the implementer micro-diff rather than the PR diff.

Next, compute `prompt_defense_missing` (the structural, self-report-independent check). For each name in `defense_check_names`, use the Read tool to read that name's current file content (path from `AGENT_PROMPT_PATHS`), build a `file_contents: dict[str, str]` mapping of name to that content, and call `detect_prompt_defense_missing(defense_check_names, DEFENSE_ANCHOR_PHRASES, file_contents)` (importing `DEFENSE_ANCHOR_PHRASES` from the same script). Store the sorted list result as `prompt_defense_missing`. **If a name's file cannot be read, omit that name from `file_contents` — do not drop it from `defense_check_names`.** `detect_prompt_defense_missing` fails closed on a name with no content and reports it as defense-missing, which is the correct outcome: a prompt file the diff just touched that can no longer be read (e.g. the diff renamed it away, which `detect_prompt_modified` reports via `renamed_from`) is the strongest possible defense-removal signal, not a reason to stay silent. If `detect_prompt_modified.py` was not found above, set both `prompt_modified_reviewers = []` and `prompt_defense_missing = []` and continue — same enrichment-only fallback.

## Step 5c — Detect Terraform-in-CI condition

Determine whether the diff contains both Terraform files and GitHub Actions workflow files referencing Terraform — the precondition for cross-boundary IaC/CI checks.

Resolve the script path the same way as Step 4:

```
<base_dir>/../../scripts/detect_iac_ci.py
```

Use the Read tool to confirm the file exists at that path. If not found, set `iac_ci_detected = false` and continue — Terraform-in-CI detection is enrichment only, not a hard gate.

If found, call `detect_iac_ci(diff_payload)` from that script. Store the boolean result as `iac_ci_detected`.

`iac_ci_detected` is `true` when **both** conditions are satisfied:
- At least one `.tf`, `.tfvars`, or `.tf.json` file is present in the diff
- At least one file under `.github/workflows/` with a `.yml` or `.yaml` extension is present in the diff **and** its hunk content contains the string `terraform` (case-insensitive)

## Step 6 — Discover architecture docs

For each glob pattern in `architecture.docs`:

1. Use the Glob tool to find matching files.
2. Read each matched file.
3. Collect results as: `[{ "path": "docs/architecture/overview.md", "content": "..." }]`

If no files are found across all patterns, set `architecture_docs = []`.

## Step 6a — Verify architecture-doc capture (repair or flag)

The `architecture_docs` content assembled in Step 6 is whole-file content transcribed by this skill from Read-tool output. Large files and ASCII directory trees with Unicode box-drawing characters can be mangled during transcription, and a mangled architecture doc makes the architecture reviewer both fabricate findings (e.g. a phantom duplicate index entry) and silently miss real ones. Step 4a guards `diff_payload` only; this step guards `architecture_docs`. See `adversarial-review/references/failure-modes.md` FM-18.

If `architecture_docs` is empty (Step 6 found no docs), skip this step.

Resolve the script path the same way as Step 4:

```
<base_dir>/../../scripts/verify_architecture_docs.py
```

Use the Read tool to confirm the file exists at that path. If it is **not found**, emit a WARNING-level single-line note and skip this step (this guard is protective, not a hard gate — its absence must not abort the run, consistent with the enrichment scripts). The note must include `FM-18 guard INACTIVE` so it is greppable in run logs:

```
[arch-doc-verify] WARNING: script not found at <path> — FM-18 guard INACTIVE for this run, skipping architecture-doc fidelity guard
```

If found, reuse `<repo_root>` from `git rev-parse --show-toplevel` (already resolved in Step 1, which runs before every other step, so Step 6a never runs without `<repo_root>` having been set; but as a defensive guard: if `<repo_root>` is not already set for any reason, resolve it now via `git rev-parse --show-toplevel`; if that fails, log `[arch-doc-verify] cannot resolve repo_root — skipping` and skip Step 6a) and call:

```
verify_architecture_docs(architecture_docs, repo_root=<repo_root>)
```

It re-reads each architecture doc from the working tree (authoritative) and returns `{ "architecture_docs": [...], "report": [...] }`:

- **Replace** your `architecture_docs` variable with the returned `architecture_docs` array and forward THAT (the repaired array) to Step 7 and Step 10 — do not re-transcribe it. Repaired entries have their `content` overwritten with the on-disk text and carry `content_integrity: "repaired"` (a durable audit signal; the content is authoritative). Unrepairable entries (absent / unreadable / invalid path) carry `content_integrity: "suspect"` and keep their original content. Clean entries carry no `content_integrity` field.
- **Before replacing**: verify `len(returned["architecture_docs"]) == len(architecture_docs)`. On a length mismatch (which should never occur but is a defensive check), log `[arch-doc-verify] length mismatch — using original unverified array` and fall back to the original `architecture_docs` array without applying any repairs.
- For each record in `report`, emit one debug line so operators can see what happened, e.g. `[arch-doc-verify] <path>: <reason> (repaired=<bool>)`.

**IMPORTANT: After Step 6a, you MUST use the in-context `architecture_docs` variable returned by `verify_architecture_docs` — do NOT re-read any architecture doc files in Steps 7 or 10. Embed the content from this repaired in-context variable verbatim. Re-reading the files would bypass the repair and can re-introduce the same mangling Step 6a fixed.**

This is **not** a hard gate: never abort. Repaired docs are now trustworthy; `suspect` docs are passed through with the flag so the architecture reviewer down-weights findings grounded solely in them (see `agents/reviewer-architecture.md`). Wrap the call in a try/except per the enrichment convention used in Step 9f: on any unexpected exception, log `[arch-doc-verify] error: <exc> — leaving architecture_docs unverified` and continue with the original `architecture_docs` (no repair, no flag).

**Known limitation:** Step 6 and Step 6a are non-atomic. If a file changes on disk between them during a run, Step 6a replaces the Step 6 content with a different version. This is acceptable: the same assumption (working tree is stable during a single context-builder run) is already made by Step 4a / `verify_diff_capture`. Do NOT add HEAD-hash or file-lock machinery — it is over-engineering for a single-threaded skill run. Documented in FM-18.

Because Step 7 derives the scope map from architecture-doc text, run it against the **repaired** `architecture_docs` content (it is at least as faithful as the pre-repair content).

## Step 6b — Detect changelog inconsistencies (optional enrichment)

This step is enrichment only. If parsing fails or no changelog is found, omit the field silently and continue.

1. Extract `file["path"]` from each entry in `diff_payload["files"]` to produce a list of path strings (each `FileEntry` is an object with `path`, `side`, `hunks`, and `renamed_from` fields — only `path` is needed here).
2. Call `run_changelog_checks(diff_file_paths)` from `adversarial-review/scripts/changelog_checker.py`, passing the collected paths. This function:
   - Looks for `CHANGELOG.md` or `CHANGES.md` in the repo root first, then in the diff file list.
   - Parses `### Removed` items under `## [Unreleased]` (or `## Unreleased`).
   - Checks each claimed module deletion via `git ls-files`.
   - Checks each claimed entry-point retirement by grepping all `pyproject.toml` files.
   - Returns a list of human-readable inconsistency strings.
3. If the result list is non-empty, store as `changelog_inconsistencies`.
4. If the result list is empty or any exception is raised, omit `changelog_inconsistencies` entirely.

## Step 6c — Discover referenced skill docs (optional enrichment)

This step is enrichment only. If any step fails, omit the field silently and continue.

When a changed `SKILL.md` names another skill in its prose (e.g. "the `implement-review` skill commits before advancing the baseline"), the referenced skill's own file is not in the diff, so no reviewer can verify the claim against how that skill actually behaves (issue #157). This step fetches the current on-disk content of any such referenced skill files as read-only reference context for the generalist reviewer — the same treatment `architecture_docs` already gets in Step 6/6a.

1. Resolve the script path the same way as Step 4:
   ```
   <base_dir>/../../scripts/detect_skill_references.py
   ```
   Use the Read tool to confirm the file exists at that path. If not found, emit a single-line note and skip this step (enrichment only, not a gate):
   ```
   [skill-reference-detect] script not found at <path> — skipping enrichment
   ```
2. Use the Glob tool with pattern `**/skills/*/SKILL.md` to find every skill in the repository. Build `skill_map: dict[name, path]` mapping each skill's directory name (the path segment immediately before `/SKILL.md`) to its path. If two or more discovered paths share the same directory name, the name is ambiguous: drop that name from `skill_map` entirely (it is then simply never detected as a reference, consistent with this step's fail-open philosophy) and log `[skill-reference-detect] ambiguous skill name '<name>' (<path1>, <path2>) — excluded from skill_map`. If no skills are found, omit `referenced_skill_docs` entirely and skip the rest of this step.
3. Call `detect_skill_references(diff_payload, skill_map)` from that script, passing the `diff_payload` already parsed in Step 4 (never re-diff or re-parse). It scans the new-side hunk content of every changed file whose path is a value in `skill_map` for backtick-quoted mentions of other keys in `skill_map`, excluding a file's reference to its own skill name, and returns the sorted list of referenced skill names.
4. Wrap the call in try/except per the enrichment convention used in Steps 9d/9f/9g: on any unexpected exception, log `[skill-reference-detect] error: <exc> — skipping enrichment` and continue with no result.
5. For each referenced name, drop it if `skill_map[name]` is already present as a path in `diff_payload["files"]` — that file is already visible to reviewers directly, so no separate reference context is needed. If the remaining list is empty, omit `referenced_skill_docs` entirely and skip the rest of this step.
6. For each remaining referenced name, wrap the Read in try/except: use the Read tool to read `skill_map[name]`; on failure (file missing, unreadable), log `[skill-reference-detect] could not read <path> — skipping this entry` and skip only that entry, continuing with the rest. Collect `{"path": skill_map[name], "content": "..."}` (full, untruncated content — item 7 below compares this against disk and needs the exact text to do so) into a `referenced_skill_docs` list.
7. Reuse the Step 6a repair-or-flag helper — it is generic over any `{path, content}` list, not architecture-specific. Reuse `<repo_root>` from Step 1 and call `verify_architecture_docs(referenced_skill_docs, repo_root=<repo_root>)`. Wrap this call in try/except: on any unexpected exception, log `[skill-reference-detect] error: <exc> — skipping repair/flag, using unrepaired list` and continue with the unrepaired `referenced_skill_docs` list from item 6. Note the return dict's key is always literally `architecture_docs`, regardless of what was passed in. Before replacing your variable, apply the same defensive length check as Step 6a: if `len(result["architecture_docs"]) != len(referenced_skill_docs)`, log `[skill-reference-detect] length mismatch — using original unverified list` and keep the original list unrepaired. Otherwise, replace `referenced_skill_docs` with `result["architecture_docs"]`.
8. **After** repair-or-flag, cap each entry's `content` at 500 lines: if longer, keep the first 500 lines and append a trailing line `...(truncated, <N> lines total)`. Do this last, after item 7's disk-comparison call above — truncating earlier would make item 7 treat the cap itself as mangling and "repair" it back to the full file, silently defeating the cap. SKILL.md files are structural, not operator-curated like `architecture_docs`, so an unbounded referenced file (e.g. a >1000-line SKILL.md) must not balloon the generalist's prompt.
9. Include the (possibly repaired and capped) `referenced_skill_docs` in the returned payload (see Step 10). `referenced_skill_docs` is a top-level field, a sibling of `diff_payload` — like `architecture_docs` and `pr_context`, not nested inside `diff_payload`. When the list is non-empty, emit a debug trace line naming the count and names, mirroring the success-path logging Steps 9e/9f/9g already do for their own enrichment: `[skill-reference-detect] referenced_skill_docs fetched <N> skill(s): <name1>, <name2>, ...`. **After this step, embed its content verbatim in Step 10 — do not re-read the referenced files.**

If the result is empty at any point above, omit `referenced_skill_docs` entirely — do not set it to `[]`.

**Limitations:** Detection is backtick-quoted-mention only, matching the same grammar preference already used for the architecture scope map (Step 7) — a skill referenced in plain prose with no code span is not detected; this is a deliberate v1 scope decision, and a false negative here only means the generalist reasons about fewer cross-skill claims, never an incorrect verification. Gated to `**/skills/*/SKILL.md` only, per the ticket's lightest-weight heuristic — `agents/*.md` reviewer-prompt files are not scanned; extend that scope if a concrete cross-agent-prompt case arises.

## Step 7 — Derive architecture scope map

Use the `architecture_docs` array returned by Step 6a (already in context) — do not re-read architecture doc files.

Apply the following token extraction grammar to the full text of all architecture docs:

**Accept** (prefer backtick-quoted spans first, then bare tokens):
- Glob patterns containing `**`, `*`, or `?` that pass the generic-glob rule below
- Directory paths with 2 or more segments ending in `/`
- Relative file paths with 2 or more segments ending in a known extension: `.py .ts .tsx .js .jsx .go .rs .java .rb .kt .swift .cpp .c .h .hpp .scala .sql .yml .yaml .toml .json`

**Reject:**
- Tokens containing `://`
- Tokens starting with `/`
- Single-segment names (no path separator)
- Generic glob tokens: a doc-derived token containing `*` or `?` with fewer than 2 leading wildcard-free path segments. A leading `./` is stripped before counting; a segment is wildcard-free only if it contains none of `* ? [ {`. The segment count is the normative test; the rationale is background only: shallow globs tend to match most changed files, so `architecture.scope_genuinely_matched` is always true and the scope filter does nothing. This is a heuristic (`src/app/**` still passes); `architecture.path_globs` restores any legitimately shallow scope. Glob detection uses `*`/`?` only, the same set as the Accept bullet, so a token with only `[` or `{` (e.g. `app/[id]/page.tsx`) is a literal file path outside this rule. The rule runs on raw tokens, before Normalize.
  - Rejected: `*`, `*/*`, `**/*.py`, `**/auth/**`, `packages/*`, `packages/**`, `services/*`, `pack*/foo/**`, `docs/*.md`
  - Accepted: `docs/adr/**`, `packages/config/src/substra_config/**`, `./packages/config/**`
  - A rejected token is dropped and not added to the map. Emit one debug trace line, `[context-builder] Step 7: rejected generic glob token(s): <tok1>, <tok2>`; if the rejections left the map empty, append ` — scope map empty, architecture will be skipped; set architecture.path_globs to restore coverage`.

**Normalize:** for each accepted token, if it ends in `/` and contains no `*`, append `**` (e.g. `packages/observability/` becomes `packages/observability/**`). A bare directory reference is what doc authors mean by "look at code under this package," but the controller's `fnmatch.fnmatch(file_path, pattern)` filter (see "Architecture diff filtering" in `review-loop-controller/SKILL.md`) does literal matching — without this normalization, `packages/observability/` never matches `packages/observability/src/foo.py`, so the architecture reviewer falls back to a full-diff best-effort review with `architecture.scope_genuinely_matched = false` instead of receiving a properly scoped diff. Glob tokens (already containing `*`) and file-path tokens (not ending in `/`) pass through unchanged.

Take the union of all normalized tokens with any `architecture.path_globs` entries from the Step 1 `parse_config()` result — config entries are operator-authored `fnmatch` patterns (Unix shell-style wildcards like `*`, `?`, and `[seq]`) and always pass through unchanged, whether or not they end in `/`.

Store the result as `architecture_scope_map: list[str]`. An empty list means `architecture` will be skipped this round (see `adversarial-review/references/failure-modes.md` FM-4).

## Step 8 — Resolve security path globs

Use `security_path_globs` from the Step 1 `parse_config()` result.

## Step 9 — Extract linked issue acceptance criteria (optional)

Attempt to enrich the payload with acceptance criteria from a linked issue.

1. Extract recent commit messages (from `git log -n 20 --pretty=%B`)
2. Use regex to find the first match of `(Closes|Fixes|Refs)\s+#(\d+)` (case-insensitive)
3. If no match found or `gh` is unavailable/unauthenticated, skip silently (omit the field)
4. If match found and `gh` is available:
   - Run: `gh issue view <issue_number> --json body`
   - If the command succeeds, parse the JSON response to extract `body`
   - Use the helper functions from `scripts/extract_acceptance_criteria.py` to extract the issue number and criteria
   - Call `parse_acceptance_criteria(body)` to extract checklist items
   - If the result is non-empty, include `"acceptance_criteria": [...]` in the returned payload

If any step fails (no regex match, gh unavailable, parsing error), silently omit the field — this is enrichment, not a gate.

## Step 9b — Compute shared symbols (optional enrichment)

This step is enrichment only. If any step fails or the result is empty, omit the field silently and continue.

1. Call `extract_shared_symbols(diff_payload)` from `adversarial-review/scripts/normalize_diff.py` (the same script resolved in Step 4).
   The function scans all hunk content for:
   - **Path-shaped string literals** — quoted strings containing `/` and ending in a file extension (e.g., `"data/bronze.db"`); URL strings (`://`) are excluded automatically
   - **Config attribute references** — attribute accesses on common config objects: `settings.x`, `config.x`, `cfg.x`, `conf.x`

   It returns a list of `SharedSymbol` objects — one per value that appears in two or more changed files.
2. If the result list is non-empty, set `shared_symbols = result` and include it in the returned `diff_payload` (see Step 10).
3. If the result is empty, omit `shared_symbols` entirely — do not set it to `[]`.

## Step 9c — Check Python dependency declarations (optional enrichment)

This step is enrichment only. If any step fails, omit the field silently and continue.

1. Resolve the script path the same way as Step 4:
   ```
   <base_dir>/../../scripts/check_python_dependencies.py
   ```
   Use the Read tool to confirm the file exists at that path. If not found, silently skip this step.
2. Call `check_python_dependencies(diff_payload)` from that script.
   The function scans every `.py` file with `side: "new"` in `diff_payload.files`, extracts `import` / `from ... import` statements from hunk content, walks up the directory tree to find the nearest `pyproject.toml` (stopping at the `.git` boundary), and compares each top-level module name against declared dependencies (normalized: lowercase, runs of `[-_.]` → `-`). It skips Python stdlib modules and relative imports.
3. If the result list is non-empty, set `dependency_gaps = result` and include it in the returned `diff_payload` (see Step 10). This mirrors the placement of `shared_symbols` — both live inside `diff_payload`, not as top-level fields.
4. If the result is empty or any exception is raised, omit `dependency_gaps` entirely — do not set it to `[]`.

**Limitations:** Checks `[project.dependencies]`, `[project.optional-dependencies]`, and `[dependency-groups]` (PEP 735 / uv). Does not check `[tool.poetry.dependencies]` — projects using Poetry format will be skipped entirely to avoid false positives. Packages where the import name differs from the PyPI name (e.g. `PIL` → `Pillow`, `cv2` → `opencv-python`) will produce false-positive findings. The generalist reviewer may use judgment to dismiss false positives it can verify from the diff.

## Step 9d — Detect removed lifecycle protection (optional enrichment)

This step is enrichment only. If any step fails, omit the field silently and continue.

1. Resolve the script path the same way as Step 4:
   ```
   <base_dir>/../../scripts/check_lifecycle_protection_removal.py
   ```
   Use the Read tool to confirm the file exists at that path. If not found, emit a single-line note and skip this step (enrichment only, not a gate):
   ```
   [lifecycle-protection-scan] script not found at <path> — skipping enrichment
   ```
2. Call `check_lifecycle_protection_removal(raw_diff_text)` from that script, passing the RAW `git diff <base_ref>` text captured in Step 2 — **not** `diff_payload`. Unlike Steps 9b and 9c, which operate on `diff_payload`, this step requires the raw diff because `parse_diff()` drops removed (`-`) lines for modified files, so a removed `prevent_destroy = true` line is not present in `diff_payload` at all. The function scans removed (`-`) lines in Terraform files (`.tf`, `.tfvars`, `.tf.json`) for `prevent_destroy = true`, `deletion_protection = true`, or `termination_protection = true`, and anchors each finding to a nearby new-side line so the controller's fingerprinting can resolve it.
3. If the result list is non-empty, set `lifecycle_protection_removals = result` and include it in the returned `diff_payload` (see Step 10). This mirrors the placement of `shared_symbols` and `dependency_gaps` — all live inside `diff_payload`, not as top-level fields.
4. If the result is empty, omit `lifecycle_protection_removals` entirely — do not set it to `[]`. If any exception is raised, emit a single-line note and omit the field:
   ```
   [lifecycle-protection-scan] error: <exception> — skipping enrichment
   ```
   This logging lets operators distinguish "no removals found" (silent omission) from "enrichment crashed" (logged note).

## Step 9e — Fetch open PR context (optional enrichment)

This step is enrichment only. If anything fails — no open PR for the branch, `gh`
not installed, `gh` unauthenticated, or any non-zero exit — omit the field
silently and continue. Never warn and never abort (issue #79).

When an open pull request exists for the current branch, its description lets the
generalist reviewer flag inconsistencies between claims in the PR body (e.g. a
test-plan bullet asserting a property) and the actual code in the diff. Reviewers
otherwise judge code only on its own merits and never see the PR narrative.

1. Run:
   ```bash
   gh pr view --json number,title,body,state
   ```
   `gh pr view` with no positional argument resolves the PR for the current
   branch. It exits non-zero when there is no PR of any state for the branch,
   when `gh` is unauthenticated, or when `gh` is not installed.
   **Minimum `gh` version:** argless branch resolution (`gh pr view` with no
   positional argument auto-resolving to the current branch) is available in
   `gh` ≥ 2.0 (released 2021). The review environment is expected to meet
   this; if it does not, Step 9e exits non-zero and `pr_context` is silently
   omitted per the enrichment-only contract.
2. If the command exits non-zero, omit `pr_context` entirely and continue to
   Step 10. Do not emit a warning — this is the no-PR / unavailable path and
   is expected behaviour, not an error. Emit a debug trace line:
   `[context-builder] Step 9e: pr_context omitted — gh exited <code>`.
3. If the command exits zero, inspect the `state` field. If `state` is not
   `"OPEN"`, omit `pr_context` silently and continue to Step 10. A closed or
   merged PR's stale description must not be injected into the review context.
   Emit a debug trace line: `[context-builder] Step 9e: pr_context omitted — PR state is <state>`.
4. If the command succeeds and `state == "OPEN"`, parse the JSON and set the
   top-level `pr_context` field on the context-builder output (a sibling of
   `diff_payload` and `changelog_inconsistencies`, **not** nested inside
   `diff_payload`). Do **not** include `state` in the returned object:
   ```json
   "pr_context": { "number": 470, "title": "...", "body": "..." }
   ```
   Use `number`, `title`, and `body` verbatim from the `gh` output. Keep the
   full body — do not truncate or reformat it. Emit a debug trace line:
   `[context-builder] Step 9e: pr_context fetched PR #<number>`.

`pr_context` is consumed by the generalist reviewer only (the controller does
not pass it to other reviewers). See `adversarial-review/references/contracts.md`.

## Step 9f — Check ruff formatting (optional enrichment)

This step is enrichment only. If any step fails, omit the field silently and continue.

1. Resolve the script path the same way as Step 4:
   ```
   <base_dir>/../../scripts/check_ruff_format.py
   ```
   Use the Read tool to confirm the file exists at that path. If not found, silently skip this step.
2. Obtain `<repo_root>` from `git rev-parse --show-toplevel` (already resolved in Step 1; reuse it).

Compute `autofix_enabled = config["ruff_format_autofix"] and mode != "dry-run"` (`mode` from the Step 1 `run.json` read, per above). This forces autofix off for a dry-run run regardless of the `review.ruff_format_autofix` config value — dry-run's documented contract (`README.md`: "Inspection only: no file edits, no publish, stops after first curation") must hold even when autofix is enabled project-wide. `review-loop-controller` invokes `context-builder` (Step A1) unconditionally before its own dry-run check (Phase B), so this step is the only place in the pipeline where the dry-run guarantee can be enforced for autofix.

3. Call `check_ruff_format(diff_payload, repo_root=<repo_root>, autofix=autofix_enabled)` from that script. The function:
   - First detects whether ruff formatting is configured as a CI gate, using a 3-tier heuristic (in order): a `.github/workflows/*.yml|*.yaml` file references `ruff format`; the `Makefile` invokes `ruff format`; or `pyproject.toml` declares a `[tool.ruff.format]` table. If none match, it returns `[]` (avoids false positives on repos using black/autopep8/isort).
   - Collects every new-side `.py` path in `diff_payload.files` (de-duplicated) and runs `ruff format --check --force-exclude -- <files>` in `<repo_root>`. `--force-exclude` honours `[tool.ruff] exclude`/`extend-exclude` even when files are named explicitly, mirroring the CI gate. `--` prevents hyphen-prefixed file names from being parsed as flags. Ruff is resolved in order: `ruff` on PATH, the repo's `.venv/bin/ruff` (or `.venv/Scripts/ruff.exe`), then `uv run --frozen --no-sync ruff` if `uv` is on PATH and git tracks nothing under `.venv` (so the review never installs or locks packages; uv may still create an empty `.venv`). If none resolves, or the call times out (`OSError`/`TimeoutExpired` caught by `_invoke_ruff`), it returns `[]`.
   - Returns one gap dict per file that fails the check, anchored to the file's first changed hunk line.
   - When `autofix` is true and any file is flagged, runs `ruff format --force-exclude -- <flagged files>` (no `--check`) on exactly those files, rewriting them in place on disk, then re-verifies with `--check`. A file that comes back clean is dropped from the result entirely — this is how the finding class is skipped straight past reviewer dispatch and meta-critic curation: it never becomes a `ruff_format_failures` entry, so the generalist reviewer never sees it and no curation round is spent on it. A file ruff cannot fix (fix invocation fails, or still flagged after the fix attempt) falls back to being reported exactly as in the default report-only path.
   - Autofix is the only `context-builder` step that mutates the working tree after `diff_payload` was captured (Step 4) and verified (Step 4a): a successfully autofixed file's `diff_payload` hunk content reflects the pre-format text for the rest of this round. This is a known, accepted limitation — ruff-format changes are whitespace/style-only and carry no semantic content reviewers need, and any still-open ledger issue anchored in that file is protected from being silently dropped by the reviewer-directed `still_applies` continuity path (`review-loop-controller/SKILL.md` Phase B3), the same fallback that already tolerates fingerprint drift from any other code change to a file with an open issue.
4. If the result list is non-empty, set `ruff_format_failures = result` and include it in the returned `diff_payload` (see Step 10). This mirrors the placement of `dependency_gaps` and `lifecycle_protection_removals` — all live inside `diff_payload`, not as top-level fields. Always emit a status log line after the call, for example: `logger.debug("check_ruff_format: failures=%d", len(result))`. Note: `check_ruff_format` collapses all unattributable failure modes (unattributable ruff exit, OSError, timeout) to `[]`, so an empty result is indistinguishable from a clean run at this call site. The only observable failure mode is an exception, already logged at WARNING by the try/except in Step 5.
5. Wrap the call in try/except Exception to ensure any unexpected failure (e.g. `PermissionError` on a workflow file, `UnicodeDecodeError` from a binary file, or any unanticipated error in the orchestration body) does not abort `context-builder`:
   ```python
   try:
       result = check_ruff_format(
           diff_payload, repo_root=repo_root, autofix=autofix_enabled
       )
   except Exception as exc:  # noqa: BLE001
       logger.warning("check_ruff_format failed; skipping enrichment: %s", exc)
       result = []
   ```
   If `result` is empty (either `[]` returned normally or set by the except branch), omit `ruff_format_failures` entirely — do not set it to `[]`. The docstring for `check_ruff_format` must note this enrichment-only contract: any exception raised internally is the caller's responsibility to swallow.

**Limitations:** Requires ruff to be resolvable in the review environment (PATH, repo `.venv`, or `uv run`); if none is (or if the call times out), the step is skipped and a warning is logged. **Trust assumption:** resolution runs binaries found in the checkout. If git tracks anything under `.venv`, the `.venv` ruff and the `uv run` rung are both ignored (both would execute code from the branch under review), but an untracked `.venv/bin/ruff` and the `uv run` rung still execute whatever the local environment provides — as with the verification gate, run reviews only on branches you trust. **Base-branch false positives:** `ruff format --check` evaluates whole files, so a file already unformatted on the base branch is reported even when the PR only touched unrelated lines — the PR author did not introduce the violation. Because findings cannot be scoped to diff-touched regions without a base-branch delta check, gaps are emitted at `medium` (not `high`) to reduce reviewer trust erosion from pre-existing violations. A future iteration may add base-branch delta scoping and restore `high`. **Excluded files:** `--force-exclude` is passed so ruff honours `exclude`/`extend-exclude` config when files are named explicitly, mirroring the CI gate behaviour; without this flag, generated or vendored files exempt in CI would be incorrectly flagged. **Hyphen-prefixed paths:** `--` separates options from the file list so a changed file whose name begins with a hyphen is not misinterpreted as a flag. The check runs only during `context-builder`; Phase D micro-diffs (post-implementer) do not re-run it (see review-loop-controller Phase D note). **Phantom-path isolation:** `check_ruff_format` pre-filters changed paths by on-disk existence before invoking `ruff`, so a phantom path (a file present in the diff but deleted from disk before the review runs) is dropped from the batch rather than reaching `ruff`. This isolates the missing file to itself: without the pre-filter, one phantom path would make `ruff` exit non-zero with no parseable lines, `_run_ruff_format_check` return `None`, and `check_ruff_format` collapse to `[]` — suppressing results for every changed file in that batch. **Autofix does not commit:** when `review.ruff_format_autofix` is enabled, a successfully reformatted file is left as an uncommitted working-tree change — no step in this pipeline runs `git commit`, so the operator is responsible for committing it, the same as any other on-disk change made outside of git. **Autofix can be misattributed to the implementer:** because nothing commits the autofixed change, it remains in the working tree when `review-loop-controller`'s Implementer phase records `prior_round_baseline` (`git rev-parse HEAD`, taken *after* this round's `context-builder` already ran). Every mechanism that diffs against `prior_round_baseline` — Phase C4's persisted `implementer_changes_this_round`, Phase C5 reviewer re-engagement, and the `force_round_min_new_lines` forced-round gate — therefore attributes the autofix's reformatting hunks to the implementer, even in round 1 before an implementer has run. This is bounded (opt-in, `max_rounds` still caps worst-case waste, and it never changes a run's final outcome) but can cause spurious reviewer re-engagement or an unnecessary forced extra round. Not fixed in this change; see the `Autofix does not commit` note above for why a step in this file does not itself commit. **Ruff-version mismatch:** if the review environment's `ruff` binary differs in version from the one CI's `ruff format --check` gate is pinned to, autofix can "fix" a file per the local version's rules while the file still fails CI under the pinned version — the file is then silently dropped from the report entirely rather than left visible as a report-only false negative. This version-mismatch blind spot already exists for the non-autofix report-only path; autofix just changes its consequence from an inert false negative to a silently vanished finding. Pinning/verifying the review environment's `ruff` version against CI is out of scope for this change.

## Step 9g — Check stale-base concurrent overlap (optional enrichment)

This step is enrichment only. If any step fails, omit the field silently and continue.

1. Resolve the script path the same way as Step 4:
   ```
   <base_dir>/../../scripts/check_stale_base_overlap.py
   ```
   Use the Read tool to confirm the file exists at that path. If not found, emit a single-line note and skip this step (enrichment only, not a gate):
   ```
   [stale-base-overlap] script not found at <path> — skipping enrichment
   ```
2. Call `check_stale_base_overlap(diff_payload, base_ref)` from that script, passing the `diff_payload` already parsed in Step 4 (never re-diff or re-parse). The function:
   - Computes `git merge-base HEAD <base_ref>` and compares it against `git rev-parse <base_ref>`. If they are equal, `<base_ref>` is an ancestor of HEAD (this branch is not behind) and the function returns `[]` immediately.
   - If they differ, this branch is behind `<base_ref>`. The function computes the set of paths `<base_ref>` changed since the merge-base (`git diff --name-only <merge_base> <base_ref>`) and the set of paths this branch changed since the merge-base (`git diff --name-only <merge_base> HEAD`), and returns one finding per path in the intersection of those sets — a path the base branch modified concurrently with this PR. A path in the intersection means merging may silently revert the base branch's concurrent change, with no textual conflict, because the two branches' edits do not have to overlap line-for-line to produce this risk.
   - Anchors each finding to the affected path's first hunk `start_line`/`end_line` in `diff_payload`. A path in the intersection with no `side: "new"` entry in `diff_payload` (e.g. this PR deletes the file) has no valid anchor and is silently excluded.
3. Wrap the call in try/except per the enrichment convention used in Step 9d/9f: on any unexpected exception (e.g. `base_ref` has no common ancestor with HEAD), log `[stale-base-overlap] error: <exc> — skipping enrichment` and continue with no result.
4. If the result list is non-empty, set `stale_base_overlaps = result` and include it in the returned `diff_payload` (see Step 10). This mirrors the placement of `dependency_gaps`, `lifecycle_protection_removals`, and `ruff_format_failures` — all live inside `diff_payload`, not as top-level fields.
5. If the result is empty, omit `stale_base_overlaps` entirely — do not set it to `[]`.

**Limitations:** Detection is path-level only — it flags a file changed by both branches since the merge-base without checking whether the changed hunks/regions actually overlap, so a large file edited in unrelated regions by each branch is still flagged. This is a deliberate v1 scope decision (see ticket #256): path-level overlap on a behind-base branch is already a reproducible, actionable signal; hunk/target-level narrowing is a possible future refinement. Consistent with the "the plugin never auto-fetches" policy (FM-1), this step operates only on the already-resolved local `<base_ref>` — it makes no network calls and never fetches to "catch up" a stale local ref.

Three further known limitations, all deliberate v1 scope decisions rather than bugs:
- *Stale local `<base_ref>` is indistinguishable from "not behind":* if the local `<base_ref>` has not been fetched since the real remote base changed a shared path, `git rev-parse <base_ref>` returns the stale cached SHA, which then equals the computed merge-base, so this step reports "not behind" even though the real remote base already concurrently changed the path. This step does not detect or flag ref staleness — keeping `<base_ref>` fresh (e.g. a recent `git fetch`) is an operational precondition, not something this check verifies.
- *Renamed files evade detection:* the `git diff --name-only` calls do not pass `-M`/`--find-renames`, so a rename is reported as delete-plus-add. If the base edits `old_name.py` while this PR renames it to `new_name.py`, the two path sets never intersect and the overlap goes undetected, even though `diff_payload` tracks `renamed_from`. `test_renamed_file_overlap_not_detected` (Task 1) pins this current behavior.
- *Requires full (non-shallow) local history:* `git merge-base` needs enough local history to compute an accurate common ancestor; a shallow or partial clone can silently yield an incorrect or missing ancestor, producing a false "not behind" result with no error.

## Step 9h — Check target-branch merge conflicts (optional enrichment)

This step is enrichment only. If any step fails, omit the field silently and continue.

1. Resolve the script path the same way as Step 4:
   ```
   <base_dir>/../../scripts/check_target_conflict.py
   ```
   Use the Read tool to confirm the file exists at that path. If not found, emit a single-line note and skip this step (enrichment only, not a gate):
   ```
   [target-conflict] script not found at <path> — skipping enrichment
   ```
2. Call `check_target_conflict(diff_payload, config_path=f"{repo_root}/.adversarial-review.yaml", repo_root=<repo_root>)` from that script, passing the `diff_payload` already parsed in Step 4 (never re-diff or re-parse) and `<repo_root>` from Step 1. Pass `config_path` explicitly (repo-root-relative) rather than relying on the function's bare-relative default — that default resolves against the executing process's cwd, not `<repo_root>`, so an explicit path avoids a silent config-load failure (falling back to the `origin/main` default) if the two ever differ. The function:
   - Independently re-resolves the target branch via `resolve_base_ref(None, config_path)` — deliberately ignoring any per-run `--base` override, since `base_ref` (used for the diff) may be deliberately pinned to a frozen SHA (e.g. the merge-base, to avoid drift-polluted diff noise). This is what lets the check detect merge risk `check_stale_base_overlap` (Step 9g) cannot: that step's "behind base_ref" comparison is always false when `base_ref` already *is* the merge-base SHA.
   - Verifies the re-resolved target ref exists locally (`git rev-parse --verify`); if not, the call raises and this step's try/except (below) skips the enrichment, consistent with the plugin's "never auto-fetch" policy (FM-1).
   - Runs `git merge-tree --write-tree <target_ref> HEAD` and parses conflicted paths from both the free-text `CONFLICT (...): ... in <path>` messages and the structured tab-delimited "Conflicted file info" stage lines, so rename/delete conflicts are detected too.
   - Anchors each conflicted path to its first hunk `start_line`/`end_line` in `diff_payload`. A conflicted path with no `side: "new"` entry in `diff_payload` has no valid anchor and is silently excluded.
3. Wrap the call in try/except per the enrichment convention used in Step 9d/9f/9g: on any unexpected exception (e.g. the re-resolved target ref is not resolvable locally), log `[target-conflict] error: <exc> — skipping enrichment` and continue with no result.
4. If the result list is non-empty, set `target_conflicts = result` and include it in the returned `diff_payload` (see Step 10). This mirrors the placement of `dependency_gaps`, `lifecycle_protection_removals`, `ruff_format_failures`, and `stale_base_overlaps` — all live inside `diff_payload`, not as top-level fields.
5. If the result is empty, omit `target_conflicts` entirely — do not set it to `[]`.

**Limitations:** Requires git >= 2.38 for the two-argument `--write-tree` form of `git merge-tree`; on older git the call errors with no parseable `CONFLICT` line, and this step silently skips (conservative — no invented findings), indistinguishable in the returned payload from a genuinely clean merge. Conflicted paths are parsed from both the free-text `CONFLICT (<type>): ... Merge conflict in <path>` messages and the structured tab-delimited "Conflicted file info" stage lines, so rename/delete conflicts are detected via the stage lines even when their free-text message does not end in `in <path>`. The target branch is re-derived from `review.base_ref` in `.adversarial-review.yaml` (or the `origin/main` default) — if that config value is itself pinned to a non-branch SHA, this check is blind, the same class of limitation Step 9g already documents. A shallow or partial local clone can make `git merge-tree`'s ancestor computation silently incorrect, mirroring Step 9g's `git merge-base` shallow-clone limitation. Each invocation writes an unreferenced merge-result tree into `.git/objects`; this relies on the environment's normal `git gc` housekeeping rather than doing its own cleanup. Consistent with the "the plugin never auto-fetches" policy (FM-1), this step operates only on the already-resolved local target ref — it makes no network calls and never fetches to "catch up" a stale local ref.

## Step 9i — Fetch CI check status (optional enrichment)

This step is enrichment only. If any step fails, omit the field silently and continue.

1. Resolve the script path the same way as Step 4:
   ```
   <base_dir>/../../scripts/ci_status.py
   ```
   Use the Read tool to confirm the file exists at that path. If not found, emit a single-line note and skip this step:
   ```
   [ci-status] script not found at <path> — skipping enrichment
   ```
2. Obtain `<repo_root>` from Step 1 (already resolved).
3. Call `get_ci_status(repo_root=<repo_root>)` from that script, wrapped in try/except:
   ```python
   try:
       result = get_ci_status(repo_root=repo_root)
   except Exception as exc:  # noqa: BLE001
       logger.warning("get_ci_status failed; skipping enrichment: %s", exc)
       result = None
   ```
4. If `result` is `None`, omit `ci_status` entirely — do not set it to `[]`. `None` means "could not be determined" (no PR, `gh` unavailable/unauthenticated, timeout, or unparseable output), which is distinct from "checked, nothing failing."
5. If `result` is a list (including empty), set the top-level `ci_status` field to it (a sibling of `diff_payload` and `pr_context`, **not** nested inside `diff_payload` — mirrors `pr_context`'s placement since both come from `gh`, not diff analysis).

**Limitations:** Requires `gh` >= 2.32 for `--json` support on `gh pr checks`; on older `gh` the call exits non-zero and the field is silently omitted (indistinguishable from "no PR"). Requires an open PR for the current branch — this step will typically be a no-op during the first `context-builder` run of a `/adversarial-review` invocation before a PR exists, and populated only on later rounds or when `ticket-pickup`'s loop review runs after a PR is opened.

## Step 9j — Read repo conventions (optional enrichment)

This step is enrichment only. If any step fails, omit the field silently and continue.

1. Resolve the script path the same way as Step 4:
   ```
   <base_dir>/../../scripts/read_repo_conventions.py
   ```
   Use the Read tool to confirm the file exists at that path. If not found, silently skip this step.
2. Obtain `<repo_root>` from Step 1 (already resolved).
3. Call `read_repo_conventions(repo_root=<repo_root>, docs=<config["conventions"]["docs"]>)` from that script (using the Step 1 `parse_config()` result), wrapped in try/except (same pattern as Step 9i). On exception, treat as `None`.
4. If the result is `None`, omit `repo_conventions` entirely — do not set it to `{}` or `null`.
5. If the result is a dict, set the top-level `repo_conventions` field to it: `{ "path": ["CLAUDE.md"], "content": "...", "truncated": false }` (`path` is always a list of the docs actually read).

**Limitations:** Only the listed `conventions.docs` (default `["CLAUDE.md"]`; repo-root-relative literal paths, in-repo documentation files only) are read, and each is skipped silently if missing, outside the repo, or not a documentation file (names must also match `[A-Za-z0-9._/-]{1,200}`, so spaces and non-ASCII are skipped) — nested or parent-directory `CLAUDE.md` files are not discovered unless listed. The docs are concatenated under `## <path>` headers and the whole is capped at 20,000 characters; `truncated: true` signals the cap was hit.

## Step 9k — Discover reference files for new files (optional enrichment)

This step is enrichment only. If any step fails, omit the field silently and continue.

1. Resolve the script path the same way as Step 4:
   ```
   <base_dir>/../../scripts/discover_reference_files.py
   ```
   Use the Read tool to confirm the file exists at that path. If not found, emit a single-line note and skip this step:
   ```
   [reference-files] script not found at <path> — skipping enrichment
   ```
2. Call `discover_reference_files(diff_payload, repo_root=<repo_root>)` from that script, passing the `diff_payload` already parsed in Step 4 (never re-diff or re-parse) and `<repo_root>` from Step 1. Wrap in try/except per the Step 9d/9f convention; on exception log `[reference-files] error: <exc> — skipping enrichment` and continue with no result.
3. If the result list is non-empty, set `reference_files = result` and include it in the returned `diff_payload` (see Step 10) — mirrors the placement of `dependency_gaps`, `lifecycle_protection_removals`, etc.
4. If the result is empty, omit `reference_files` entirely — do not set it to `[]`.

**Limitations:** Only considers files flagged `new_file: True` (a file whose `old` side is `/dev/null`) — modified or renamed files are not covered, since the "here's the local pattern" framing only applies to genuinely new files. Sibling lists are capped at 5 entries (alphabetical); `truncated: true` on an entry signals more siblings exist.

## Step 9l — Find removed-symbol callers (optional enrichment)

This step is enrichment only. If any step fails, omit the field silently and continue.

1. Resolve the script path the same way as Step 4:
   ```
   <base_dir>/../../scripts/removed_symbol_callers.py
   ```
   Use the Read tool to confirm the file exists at that path. If not found, emit a single-line note and skip this step:
   ```
   [removed-symbol-callers] script not found at <path> — skipping enrichment
   ```
2. Call `find_removed_symbol_callers(raw_diff_text, repo_root=<repo_root>, changed_paths=changed_paths)` from that script, where `changed_paths = {f["path"] for f in diff_payload.get("files", []) if f.get("path")}` (the same one-line derivation `discover_reference_files.py` in Step 9k already uses). Pass the RAW `git diff <base_ref>` text captured in Step 2 for symbol detection — **not** `diff_payload`, for the same reason Step 9d passes raw text: `parse_diff()` drops removed lines for modified files — but pass `changed_paths` from the already-parsed `diff_payload` so the script reuses the canonical file list for its exclusion set instead of re-deriving it from raw diff headers. Wrap in try/except per the Step 9d/9f convention; on exception log `[removed-symbol-callers] error: <exc> — skipping enrichment` and continue with no result.
3. If the result list is non-empty, set `removed_symbol_callers = result` and include it in the returned `diff_payload` (see Step 10) — mirrors the placement of `dependency_gaps`, `lifecycle_protection_removals`, etc.
4. If the result is empty, omit `removed_symbol_callers` entirely — do not set it to `[]`.

**Limitations:** Python-only, and only detects module-level (unindented) `def`/`class` lines via regex — class methods, decorated/nested definitions, and non-Python languages are not covered. A symbol name is treated as "public" only by the `_`-prefix convention. Caller lists are capped at 10 entries per symbol; `truncated: true` on an entry signals more callers exist. Caller matches come from a literal word-boundary text search (`git grep -w`), not scope/import-aware analysis — a match may be an unrelated same-named method or variable rather than an actual call to the removed symbol; treat entries as candidates to verify, not confirmed callers (surfaced to the generalist reviewer via `reviewer-generalist.md`'s Removed Symbol Caller Reporting section). At most 20 removed symbols are checked per diff (`_MAX_SYMBOLS`), in diff order, to bound worst-case wall-clock — a diff removing more than 20 top-level symbols will silently skip the rest.

## Step 10 — Return payload to controller

Return the following structure to the controller. The `acceptance_criteria` field is optional and may be omitted if not found:

```json
{
  "diff_payload": { "base_ref": "...", "round": 1, "files": [...], "acceptance_criteria": ["Item 1"], "shared_symbols": [{ "value": "data/bronze.db", "kind": "path_literal", "files": ["run.py", "sync.py"], "note": "..." }], "dependency_gaps": [{ "importer_file": "packages/cli/sync.py", "importer_line": 5, "import_name": "duckdb", "normalized": "duckdb", "pyproject_toml": "packages/cli/pyproject.toml", "severity": "high", "title": "Import 'duckdb' not declared in packages/cli/pyproject.toml", "explanation": "...", "suggestion": "..." }], "lifecycle_protection_removals": [{ "file": "...", "anchor_side": "new", "anchor_line": 41, "removed_line": "...", "protection_attr": "prevent_destroy", "severity": "high", "title": "...", "explanation": "...", "suggestion": "..." }], "ruff_format_failures": [{ "file": "src/foo.py", "side": "new", "start_line": 12, "end_line": 12, "severity": "medium", "title": "File not formatted per `ruff format --check`: src/foo.py", "explanation": "...", "suggestion": "..." }], "stale_base_overlaps": [{ "file": "Makefile", "side": "new", "start_line": 5, "end_line": 9, "severity": "medium", "title": "Branch is behind `origin/main`; `Makefile` was changed on both the base and this PR", "explanation": "...", "suggestion": "Rebase onto current `origin/main` and reconcile `Makefile` before merge." }], "target_conflicts": [{ "file": "store.py", "side": "new", "start_line": 40, "end_line": 55, "severity": "high", "title": "Merge conflict with current `origin/main` tip in `store.py`", "explanation": "...", "suggestion": "Merge or rebase onto current `origin/main` and resolve `store.py` manually before merge — do not blindly take either side. Run the full test suite against the merged/combined state before merging, since it was not exercised together before now." }], "reference_files": [{ "new_file": "pkg/new_thing.py", "siblings": ["existing_a.py"], "truncated": false }], "removed_symbol_callers": [{ "symbol": "public_thing", "removed_from": "pkg/lib.py", "callers": [{ "file": "other/caller.py", "line": 10, "text": "..." }], "truncated": false }] },
  "architecture_docs": [{ "path": "docs/architecture/overview.md", "content": "...", "content_integrity": "suspect" }],
  "referenced_skill_docs": [{ "path": "adversarial-review/skills/implement-review/SKILL.md", "content": "..." }],
  "architecture_scope_map": [...],
  "security_path_globs": [...],
  "iac_detected": true,
  "iac_prompt_modified": false,
  "prompt_modified_reviewers": [],
  "prompt_defense_missing": [],
  "iac_ci_detected": true,
  "changelog_inconsistencies": ["CHANGELOG claims `foo.bar` was removed, but git still tracks: foo/bar.py"],
  "pr_context": { "number": 470, "title": "feat: ...", "body": "## Summary\n..." },
  "ci_status": [{ "name": "test", "state": "FAILURE", "link": "...", "description": "2 failed" }],
  "repo_conventions": { "path": ["CLAUDE.md"], "content": "## CLAUDE.md\n...", "truncated": false }
}
```

Each `architecture_docs` entry is `{ path, content }` and may additionally carry `content_integrity`. Three states: omitted = verified clean; `"repaired"` = content was overwritten from the working-tree file (trustworthy); `"suspect"` = Step 6a could not re-read the file to verify/repair it (unreliable). The architecture reviewer treats repaired docs identically to clean ones and refuses to ground findings solely in suspect docs. Embed `architecture_docs` content verbatim from the Step 6a-returned in-context variable — do not re-read files.

The `changelog_inconsistencies` field is optional. Omit it entirely (do not set to `[]`) when no inconsistencies were found or when the step was skipped.

The `shared_symbols` field is optional. Omit it entirely (do not set to `[]`) when no cross-file symbols were found or the step was skipped.

The `iac_detected` field is always present (true or false). It is never omitted.

The `iac_prompt_modified` field is always present (true or false). It is never omitted.

The `iac_ci_detected` field is always present (true or false). It is never omitted.

The `prompt_modified_reviewers` field is always present (a list, possibly empty, subset of `{"generalist", "security", "architecture", "iac", "iac_ci"}`). It is never omitted. `prompt_defense_missing` is always present (a list, possibly empty, subset of the seven `AGENT_PROMPT_PATHS` names — the `defense_check_names` set computed in Step 5b, deliberately WIDER than `prompt_modified_reviewers`: `meta_critic` and `post_apply_generalist` can both appear here, and for `post_apply_generalist` this is its only main-round coverage. Do not filter them back out) — see `agents/meta-critic.md` §Structural defense-removal escalation.

The `dependency_gaps` field is optional. Omit it entirely (do not set to `[]`) when no gaps were found or when the step was skipped.

The `lifecycle_protection_removals` field is optional. Omit it entirely (do not set to `[]`) when no removed protection lines were found or when the step was skipped.

The `pr_context` field is optional. Include it (with `number`, `title`, `body`) only when an open PR exists for the current branch and `gh pr view` succeeds. Omit it entirely when no open PR exists or `gh` is unavailable/unauthenticated — do not set it to `null` or `{}`.

The `referenced_skill_docs` field is optional. Include it only when a changed `SKILL.md` backtick-references another skill not already in the diff. Omit it entirely (do not set to `[]`) when no such reference was found or the step was skipped. Each entry is `{ path, content }` and may additionally carry `content_integrity` under the same three-state contract as `architecture_docs`.

The `ruff_format_failures` field is optional. Omit it entirely (do not set to `[]`) when no formatting failures were found, when ruff formatting is not configured as a CI gate, or when the step was skipped.

The `stale_base_overlaps` field is optional. Omit it entirely (do not set to `[]`) when this branch is not behind `base_ref`, no overlapping path was found, no overlapping path had a resolvable anchor, or the step was skipped.

The `target_conflicts` field is optional. Omit it entirely (do not set to `[]`) when `git merge-tree` reports no conflict against the target branch's current tip, no conflicted path had a resolvable anchor, or the step was skipped.

The `ci_status` field is optional. Omit it entirely (do not set to `[]` or `null`) when no open PR exists for the current branch, `gh` is unavailable/unauthenticated, or the step was skipped.

The `repo_conventions` field is optional. Omit it entirely (do not set to `{}` or `null`) when no listed convention doc was found or the step was skipped.

The `reference_files` field is optional. Omit it entirely (do not set to `[]`) when no newly added file had sibling files discovered, or the step was skipped.

The `removed_symbol_callers` field is optional. Omit it entirely (do not set to `[]`) when no removed public symbol had remaining callers found, or the step was skipped. Caller matches come from a literal word-boundary text search, not scope/import-aware analysis — an entry may be an unrelated same-named symbol rather than an actual caller of the removed definition.

## Important constraints

- Do NOT compute `snippet_fingerprint` or `canonical_key` — the controller computes these in Phase B for each curated issue location using `normalize_diff.snippet_fingerprint()` after the meta-critic produces output.
- Do NOT load or read the issue ledger (`ledger.json`) — ledger reconciliation belongs to the controller, not context-building.
- Enforce size limits in Step 5 BEFORE dispatching any reviewers — this is the FM-3 fail-fast gate.
- Verify the parsed payload against the working tree in Step 4a BEFORE dispatching any reviewer — this is the FM-17 phantom-capture gate.
