# adversarial-review/scripts

Python helper scripts used by the adversarial-review plugin. These are **bundled with the plugin** — they live here and are resolved relative to the plugin's install location, not the repository being reviewed.

## Scripts

| Script | Purpose |
|--------|---------|
| `init_run.py` | Deterministic run-init: parses per-invocation overrides, resolves base ref, wipes/writes `.adversarial-review/run.json`, and enforces the `.gitignore` guard. Used by the adversarial-review entry-point (Step 1). |
| `build_context.py` | Runs context-builder's config, diff capture and hard gates (Steps 1, 2, 3, 4, 4a, 5, 5b, 5c, 6, 7 and 8) and the optional enrichments (Steps 6b, 6c, 9 and 9b-9l, one failure-isolated table), and writes `context-round-<N>.json`; wired via `context-builder`. |
| `build_reviewer_inputs.py` | Builds the generalist, security, iac, iac_ci and architecture reviewer input files for a round from `context-round-<N>.json`, the previous round's implementer micro-diff and `ledger.json`, applying the untrusted-text truncate / tag-strip / envelope controls in code. The `meta-critic` subcommand classifies each reviewer's output (`ok`, `missing-output`, `malformed-json`, `missing-prior-issue-actions`) and writes `inputs/round-<N>/meta-critic.json` (called by `review-loop-controller`). |
| `ledger.py` | `reconcile` subcommand: reconciles `ledger.json` after meta-critic curation (iteration-policy.md "Ledger Reconciliation — Stage 1": exact carry-forward, reviewer-directed continuity, closure, new `AR-<run_id>-<seq>` ids; `--add-only` for Phase D and the verification gate), validates the curated output (FM-8 on failure) and prints the open-blocking counts. Not yet wired into `review-loop-controller`. |
| `normalize_diff.py` | Parses raw `git diff` output into the structured `DiffPayload` used by all reviewers. Used by `build_context.py` (context-builder). |
| `check_deletion_integrity.py` | Detects files marked as deleted in the diff that are still present in the git index (merge-reintroduced paths). Used by `build_context.py` (context-builder). |
| `changelog_checker.py` | Detects inconsistencies between `CHANGELOG.md` entries and actual repository state. Used by `build_context.py` (context-builder). |
| `check_ruff_format.py` | Detects whether ruff formatting is gated in the repo (CI workflow / Makefile / `[tool.ruff.format]`) and runs `ruff format --check` on changed Python files, reporting any that fail. Used by `build_context.py` (context-builder) (Step 9f). |
| `extract_acceptance_criteria.py` | Parses acceptance criteria from linked GitHub issue bodies. Used by `build_context.py` (context-builder). |
| `parse_config.py` | Deterministic, type-validated parser for `.adversarial-review.yaml` — covers `review.*`, `architecture.*`, `security.path_globs`, `limits.*`, `models.*`. Fails closed to built-in defaults per-key on a missing file, parse error, or wrong-typed value. Used by `init_run.py`, `check_target_conflict.py`, `build_context.py` (context-builder), and `review-loop-controller`. |
| `verify_diff_capture.py` | Verifies each new-side file in the parsed diff matches the working tree, catching phantom (stale/truncated) diff captures before reviewers are dispatched (FM-17). Used by `build_context.py` (context-builder). |
| `verify_architecture_docs.py` | Re-reads architecture docs from the working tree and repairs (or flags `content_integrity: suspect`) any whose assembled content was mangled before they reach the architecture reviewer (FM-18). Not called by `build_context.py`, which reads architecture docs straight from disk, so the former Step 6a transcription guard has nothing to repair. |
| `check_stale_base_overlap.py` | Detects when this branch is behind its base ref and the base branch has concurrently changed a path this PR also changes, so merging could silently revert the base's change with no textual conflict. Used by `build_context.py` (context-builder) (Step 9g). |
| `check_target_conflict.py` | Detects a real `git merge-tree` content conflict between this branch and the CURRENT tip of the target branch, independent of whatever `base_ref` was pinned to for this review's diff — closes the gap `check_stale_base_overlap.py` cannot detect when `base_ref` is a frozen merge-base SHA. Used by `build_context.py` (context-builder) (Step 9h). |
| `detect_skill_references.py` | Detects which other skills a changed `SKILL.md` file references by backtick-quoted directory name, so `build_context.py` can attach their content as read-only reference context for cross-skill spec verification (issue #157). Used by `build_context.py` (context-builder) (Step 6c). |
| `_capture_utils.py` | Shared capture/normalisation helpers (`_normalize`, `_truncate`, `_make_default_reader`) used by both `verify_diff_capture.py` and `verify_architecture_docs.py`. |
| `validate_shapes.py` | Validates payloads against the four wire-emitted JSON shapes in `references/output-schema.md` (§1 Raw Reviewer Issue, §2 Meta-Critic Output, §4 Issue Verdict, §6 Run Metrics Record). Raises `ValueError` naming the specific field/shape violation. §6 delegates to `run_metrics.validate_record`. Not wired into the controller's parse path — exercised by unit tests, which also assert the validator's vocabularies still match `output-schema.md` and `reviewer-domains.md`. |
| `ci_status.py` | Surfaces failing CI check-runs for the current branch's open PR via `gh` (issue #390). Enrichment only: fails open to `None` on no open PR, `gh` unavailable, timeout, or malformed JSON. Used by `build_context.py` (context-builder) (Step 9i). |
| `read_repo_conventions.py` | Feeds the target repo's own convention docs (`conventions.docs`, default `CLAUDE.md`; repo-relative, in-repo documentation files only) in as convention ground truth for the generalist and security reviewers, instead of reviewers inferring conventions from the diff alone (issue #390). Docs are concatenated under `## <path>` headers; `path` in the result is a list. Enrichment only: fails open to `None` when no listed doc is found or on a read error. Used by `build_context.py` (context-builder) (Step 9j). |
| `discover_reference_files.py` | Surfaces unchanged same-directory sibling files as established-pattern references for newly added files in the diff, so reviewers can check a new file against local convention instead of guessing (issue #390). Enrichment only: fails open to `[]` on any error. Used by `build_context.py` (context-builder) (Step 9k). |
| `removed_symbol_callers.py` | Finds callers of a removed public Python symbol left in files the diff never touches, a class of miss reviewers currently cannot see (issue #390). Parses raw `git diff` text directly since `normalize_diff.py`'s `DiffPayload` drops removed old-side lines for modified files. Enrichment only: fails open to `[]` on any error. Used by `build_context.py` (context-builder) (Step 9l). |

## Setup

These scripts are included when you install the adversarial-review plugin. If a script is reported as missing:

1. Verify the plugin is installed: `ls ~/.claude/plugins/` (or your configured plugin directory).
2. Re-install the plugin if the `adversarial-review/scripts/` directory is absent.
3. If running from a local clone, ensure you are in or have access to the plugin directory, not just the repository under review.

## Tests

```bash
cd adversarial-review/scripts
pytest tests/ -v
```

## Fixture corpus

`tests/fixtures/` pins reviewer *pattern behavior* (not just prompt prose) against
regression — see `tests/fixtures/README.md` for the positive/negative pair
convention. `test_fixture_corpus.py` validates structure in CI; the
`fixture-check` skill (`adversarial-review/skills/fixture-check/`) actually
dispatches each pair through its reviewer and checks the live verdict, run
on-demand rather than in CI.
