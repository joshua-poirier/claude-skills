# adversarial-review

Multi-agent PR review plugin that runs parallel reviewer agents, deduplicates findings through a meta-critic, applies fixes in the working tree, and iterates until all reviewers converge or the round cap is hit.

## Usage

```
/adversarial-review [--base <ref>] [--dry-run] [--reviewers generalist,security,architecture] [--max-rounds N] [--no-comment]
```

| Flag | Description |
|------|-------------|
| `--base <ref>` | Override the base ref for this run (default: `origin/main`) |
| `--dry-run` | Inspection only: no file edits, no publish, stops after first curation |
| `--reviewers <list>` | Comma-separated subset of reviewers to run (e.g. `generalist,security`) |
| `--max-rounds N` | Override the round cap |
| `--no-comment` | Skip publishing the summary comment |
| `--post-implementation-review` | Force the post-fix staleness pass ON for this run |
| `--no-post-implementation-review` | Force the post-fix staleness pass OFF for this run (Phase D still runs) |

## How it works

1. The diff is computed against `<base_ref>` (default: `origin/main`).
2. Three reviewer agents (generalist, security, architecture) run in parallel, each returning structured findings.
3. A meta-critic deduplicates and normalizes findings into a curated issue ledger with stable IDs (`AR-<timestamp>-<seq>`).
4. The implementer applies or rejects curated issues directly in the working tree.
5. Non-converged reviewers re-run next round; converged reviewers re-engage only if the implementer touched their scope files.
6. The loop terminates when all reviewers converge or the round cap is hit.

## Configuration

Place an optional `.adversarial-review.yaml` at the repo root to set project-wide defaults. CLI flags override these values for a single run.

```yaml
review:
  base_ref: origin/main        # default base ref
  max_rounds: 5                # maximum review rounds
  min_severity: medium         # minimum severity for convergence
  force_round_min_new_lines: 50  # force +1 round when implementer adds >= N new lines (0 disables)
  post_implementation_review: true  # post-fix staleness pass (--no-post-implementation-review disables)
  reviewers: [generalist, security, architecture]
  mode: apply                  # apply | dry-run
  publish_summary: auto        # auto | always | never

architecture:
  docs:
    - docs/architecture/**
    - docs/adr/**
    - docs/solutions-evaluation/**
  path_globs: []               # explicit scope globs (merged with doc-extracted tokens)

security:
  path_globs:
    - "**/auth/**"
    - "**/authn/**"
    - "**/authz/**"
    - "**/crypto/**"
    - "**/secrets/**"

limits:
  max_changed_files: 100
  max_diff_lines: 3000

# Override built-in defaults per-project. Only specify the keys you want to change;
# omitted keys fall back to built-in defaults individually (deep-merge, not block replacement).
models:                    # valid values: haiku, sonnet, opus
  generalist:              # supports round_1/default sub-keys; others take a flat model
    round_1: haiku        # cheap triage pass
    default: sonnet       # deeper analysis from round 2 onward
  security: sonnet
  architecture: sonnet
  meta_critic: opus          # note: underscore (snake_case), not hyphen — matches all other config keys
```

## Reviewers

| Reviewer | Scope |
|----------|-------|
| generalist | Correctness, maintainability, performance smells |
| security | Auth/authz, injection, secrets, crypto, deserialization |
| architecture | Diff compliance with repo architecture docs (auto-skipped if no docs/scope) |

## Run state

`.adversarial-review/` is created at the start of each run and is gitignored automatically. It holds `ledger.json`, `run.json`, and per-round `verdicts-round-N.json` files.

There is no resume-from-crash support in v1. A crashed run restarts from round 1; the directory is wiped unconditionally on each invocation.
