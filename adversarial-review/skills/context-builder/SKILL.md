---
name: context-builder
description: Use when starting each review round to build the normalized diff payload before reviewer dispatch.
---

## Overview

Builds the structured context for a single review round by running `adversarial-review/scripts/build_context.py`. The script reads `.adversarial-review/run.json` and the config, captures and verifies the diff, enforces the hard gates, discovers architecture docs, derives the scope map, runs every enrichment, and writes `.adversarial-review/context-round-<N>.json`. Called once per round by `review-loop-controller` before any reviewer is dispatched.

## Run

Replace `<base_dir>` with the "Base directory for this skill" path from your runtime context header:

```bash
repo_root=$(git rev-parse --show-toplevel) || exit 1
python3 "<base_dir>/../../scripts/build_context.py" --repo-root "$repo_root"
```

The script prints one JSON summary line on stdout. Parse it and branch on `status`:

- Non-zero exit or unparsable output: stop and report `Error: build_context failed: <stderr>`. When stderr is empty, use the `message` from the stdout JSON (the script prints `{"status": "error", "message": ...}` there). Do NOT fall back to hand-assembling the diff or hand-reading the YAML; stop before dispatching any reviewer.
- `status == "empty"` or `"abort"`: print `message` verbatim and stop before dispatching any reviewer.
- `status == "ok"` with a `context_path`: print each `log` line, then return the summary line to the controller. The payload is at `context_path`.
- Any other status, or `"ok"` without `context_path`: treat as the failure case above.

Parse the summary and do not read or interpret `.adversarial-review.yaml` directly — the script resolves it through `parse_config.py` and fails closed to the built-in defaults per-key.

Do not print `config_warnings` here. The entry-point and `review-loop-controller` pre-flight both already print them before this skill runs on round 1, and the config cannot change mid-run, so a third copy every round is pure noise.

Do not Read `context-round-<N>.json` into the main thread. The controller reads only the fields it needs from `context_path`.

## Context file fields

`context-round-<N>.json` can contain: `diff_payload` (with nested `acceptance_criteria`, `shared_symbols`, `dependency_gaps`, `lifecycle_protection_removals`, `ruff_format_failures`, `stale_base_overlaps`, `target_conflicts`, `reference_files`, `removed_symbol_callers`), `security_path_globs`, `iac_detected`, `iac_prompt_modified`, `iac_ci_detected`, `prompt_modified_reviewers`, `prompt_defense_missing`, `architecture_docs`, `architecture_scope_map`, `changelog_inconsistencies`, `referenced_skill_docs`, `pr_context`, `ci_status`, and `repo_conventions`. The core fields are always present; an enrichment with nothing to report is omitted, except `ci_status`, which may be `[]`. The field list is also in `adversarial-review/references/contracts.md`; field shapes are in controller Step A1 and `adversarial-review/scripts/build_reviewer_inputs.py`.

Known limitations of the enrichment steps are in `adversarial-review/references/context-builder-limitations.md`.

## Important constraints

- Do NOT compute `snippet_fingerprint` or `canonical_key` — the controller computes these in Phase B for each curated issue location using `normalize_diff.snippet_fingerprint()` after the meta-critic produces output.
- Do NOT load or read the issue ledger (`ledger.json`) — ledger reconciliation belongs to the controller, not context-building.
- Enforce size limits in Step 5 BEFORE dispatching any reviewers — this is the FM-3 fail-fast gate.
- Verify the parsed payload against the working tree in Step 4a BEFORE dispatching any reviewer — this is the FM-17 phantom-capture gate.
