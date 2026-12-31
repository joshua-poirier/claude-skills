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

1. The diff is computed against the merge-base of `<base_ref>` (default: `origin/main`) and HEAD, so commits that landed on the base after the branch point are not shown. The history must be deep enough for `git merge-base <base_ref> HEAD` to resolve; deepen a shallow clone first.
2. Three reviewer agents (generalist, security, architecture) run in parallel, each returning structured findings.
3. A meta-critic deduplicates and normalizes findings into a curated issue ledger with stable IDs (`AR-<timestamp>-<seq>`).
4. The implementer applies or rejects curated issues directly in the working tree.
5. Non-converged reviewers re-run next round; converged reviewers re-engage only if the implementer touched their scope files.
6. Before declaring convergence (apply mode), the **verification gate** runs the repo's detected test/lint suite and refuses to converge on a failure (see below).
7. The loop terminates when all reviewers converge or the round cap is hit.

## Verification gate (apply mode)

When the run would otherwise converge, the controller executes the repo's
detected test and lint entrypoints against the working tree before declaring
convergence — static review alone misses runtime defects and regressions
introduced by the review's own fixes. Detection mirrors the existing
`check_ruff_format` discipline: a command is emitted only when its tool is
actually configured.

| Detected entrypoint | Command run |
|---|---|
| Makefile `lint:` / `test:` target (recipe invokes a known tool; an empty-recipe `lint:` aggregate qualifies if a prerequisite, up to two levels deep, does) | `make lint` / `make test` |
| `pyproject.toml` `[tool.ruff]` (no `make lint`) | `ruff check .` (`uv run --frozen --no-sync ruff check .` when `uv.lock` exists) |
| `pyproject.toml` `[tool.pytest.ini_options]` (no `make test`) | `uv run pytest -q` |
| `*.tf` `required_version` + a `*.tftest.hcl` | `terraform test` |

- **`failed` vs `inconclusive`.** A command that *runs and returns non-zero* is a
  real failure: it is curated as a `high` finding (`tooling-verification-failure`)
  through the normal meta-critic → ledger path and forces another round — the run
  will not converge on a red suite or red linter. A command that *cannot be run*
  (binary missing, timeout, missing venv, or a toolchain version mismatch) is
  `inconclusive`: reported inline but never blocking, so the loop can always
  terminate. Every non-executed command is named with its reason — no silent skip.
- **Timed-out `test`.** When `make test` times out, the gate runs the test files
  that read the changed files. A targeted failure is `failed`; a targeted pass stays
  `inconclusive` with `scope: targeted`, so it never counts as a full pass.
- **Toolchain version mismatch.** When a tool declares a pinned version (e.g.
  `terraform { required_version = "~> 1.9" }`) and the on-PATH binary does not
  satisfy it, the command is classified `inconclusive` (reported with the detected
  vs required version) rather than run against the wrong CLI and trusted.
  Automatic toolchain switching is out of scope.
- **Termination.** `max_rounds` is the outer backstop; additionally, a command
  that blocks convergence twice in a row triggers an early `cap-hit` STOP so an
  unfixable command does not burn every remaining round.
- **Setup prerequisite.** Run `make install` (or `uv sync --dev`) once before the
  gate will produce non-inconclusive results for `uv`-based commands — a missing
  `.venv` is reported as `inconclusive`, not a failure.
- **⚠️ Security trust boundary.** The gate executes repo-defined commands
  (`make`, `pytest`, `terraform`) via `subprocess.run` **without sandboxing**,
  using your OS privileges. A malicious `lint:`/`test:` recipe would run on every
  convergence attempt. **Run adversarial-review in apply mode only on trusted
  branches.** Emitted commands are constrained to the detection table — no
  arbitrary recipe execution beyond the known tools.

## Configuration

Place an optional `.adversarial-review.yaml` at the repo root to set project-wide defaults. CLI flags override these values for a single run — except `review.mode`, which has no `--apply` counterpart to `--dry-run`, so a project pinned to `mode: dry-run` cannot be switched back to apply for a single run from the CLI.

The file is parsed deterministically by `scripts/parse_config.py`: it fails closed to the built-in default **per key** (never as an all-or-nothing block) on a missing or unreadable file, a YAML syntax error, or a wrong-typed value. Keys whose invalid value would silently change review behavior with no other signal — `review.min_severity`, `review.reviewers`, `review.force_round_min_new_lines`, `review.ruff_format_autofix`, `security.path_globs`, `conventions.docs`, `architecture.docs`, `architecture.path_globs`, `limits.*`, and every `models.*` value — additionally emit a warning naming the key and the consequence. So does a whole section that is not a mapping (`limits: nope`), and a config file that is unreadable or not valid YAML. Keys that *are* stamped into `run.json` (`review.base_ref`, `max_rounds`, `mode`, `post_implementation_review`, `publish_summary`) get no warning: a wrong fallback there is already visible in the run state.

```yaml
review:
  base_ref: origin/main        # default base ref
  max_rounds: 3                # maximum review rounds
  min_severity: medium         # minimum severity for convergence
  force_round_min_new_lines: 50  # force +1 round when implementer adds >= N new lines (0 disables); also gates Phase D's generalist re-dispatch on the same bar (issue #179 / SI-4)
  post_implementation_review: true  # post-fix staleness pass (--no-post-implementation-review disables)
  ruff_format_autofix: false   # auto-run `ruff format` on flagged files instead of reporting only; fixed files are not auto-committed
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

conventions:
  docs: [CLAUDE.md]             # convention docs shown to generalist + security; replaces the default, so keep CLAUDE.md in the list (repo-relative, [A-Za-z0-9._/-] names, .md/.markdown/.txt/.rst only; [] disables)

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
  meta_critic: sonnet        # note: underscore (snake_case), not hyphen — matches all other config keys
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
