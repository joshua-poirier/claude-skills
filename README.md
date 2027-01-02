# claude-skills

[![CI](https://github.com/Lubricate-AI/claude-skills/actions/workflows/pull-request.yml/badge.svg?event=pull_request)](https://github.com/Lubricate-AI/claude-skills/actions/workflows/pull-request.yml)
[![Plugin version](https://img.shields.io/badge/dynamic/json?url=https://raw.githubusercontent.com/Lubricate-AI/claude-skills/main/cognition/.claude-plugin/plugin.json&query=$.version&label=version&color=blue)](cognition/.claude-plugin/plugin.json)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Pyright](https://img.shields.io/badge/pyright-checked-informational)](https://github.com/microsoft/pyright)
[![Bandit](https://img.shields.io/badge/bandit-checked-yellow)](https://github.com/PyCQA/bandit)
[![yamllint](https://img.shields.io/badge/yamllint-checked-brightgreen)](https://github.com/adrienverge/yamllint)
[![semantic-release](https://img.shields.io/badge/semantic--release-angular-e10079?logo=semantic-release)](https://github.com/semantic-release/semantic-release)

`lubricate-ai-plugins` is a Claude Code marketplace of six plugins. Together they take a GitHub ticket from backlog to reviewed, stacked pull requests, and keep an LLM research wiki alongside the code.

## Plugins

| Plugin | Slash commands | What it does |
|--------|----------------|--------------|
| [`ticket-pickup`](ticket-pickup) | `/ticket-pickup` | Reads a GitHub ticket, writes and reviews an implementation plan, then implements, reviews and verifies it. |
| [`epic-pickup`](epic-pickup) | `/epic-breakdown`, `/epic-pickup` | Splits an epic into sub-issue tickets, then implements them in dependency order as one stacked PR chain. |
| [`backlog`](backlog) | `/backlog-labels`, `/backlog-groom`, `/backlog-pickup` | Syncs labels, finds obsolete or duplicate tickets, and works the ready backlog unattended. |
| [`adversarial-review`](adversarial-review) | `/adversarial-review` | Local review of the current branch by parallel reviewer agents, in a loop that applies fixes until it converges. |
| [`adversarial-plan-review`](adversarial-plan-review) | `/adversarial-plan-review` | The same adversarial loop applied to an implementation plan, with a plan-reviser agent applying accepted changes. |
| [`cognition`](cognition) | `/cognition-init`, `/cognition-ingest`, `/cognition-query`, `/cognition-lint`, `/cognition-log` | A Wikipedia-style knowledge wiki for papers and concepts, kept in `docs/cognition/`. |

### ticket-pickup

`/ticket-pickup --ticket <N>` is the full ticket lifecycle:

1. **Read** the ticket (and parent epic) into `.context/ticket.md`.
2. **Plan** with `superpowers:writing-plans`, lint the plan for structure and over-engineering, run `/adversarial-plan-review` on it, and archive it as a ticket comment. A plan over the change-size gate is split into sub-issues.
3. **Implement, review, verify.** `pickup_runner.py` runs these phases as headless `claude -p` children: implementation, `/adversarial-review`, a loop review that fixes findings and commits, then acceptance-criteria verification, an optional web check, and CI and merge-state checks. The PR is opened as a draft and marked ready only when no criterion is `Not met` or failed the web check, no blocking loop-review finding is open, CI and merge state pass, the tree is clean and local `HEAD` is the PR head. It resumes from `run.json` after a crash or usage cutoff.

Flags: `--epic <N>`, `--source jira` (read the ticket from Jira; claiming it, archiving the plan to it, auto-decompose, the Phase 6 web check and acceptance-test persistence are not supported yet), `--base <ref>`, `--improve-review` (file issues for reviewer coverage gaps), `--full-review`, `--no-skip-small`, `--allow-large`, `--skip-web-check`, `--copilot-review`, `--detach`.

Requires the `gh` CLI, the Claude Code CLI on `PATH`, and the `superpowers`, `ponytail`, `adversarial-plan-review` and `adversarial-review` plugins. The plan phase needs Opus access. Run state and telemetry live under `.context/runs/`. Helper scripts are documented in [`ticket-pickup/scripts/README.md`](ticket-pickup/scripts/README.md).

### epic-pickup

- `/epic-breakdown --epic <N>` is interactive. It brainstorms a design, writes it into the epic body, and creates small tickets as native sub-issues with "blocked by" links. It needs `superpowers:brainstorming`.
- `/epic-pickup --epic <N> [--tickets <csv>] [--detach]` is unattended. `dag.py` projects the sub-issue graph onto a linear order, then `epic_runner.py` runs `/ticket-pickup` once per node, each stacked on the previous node's branch. It owns the lock, resume state, drift check and stack summary, and re-running it resumes.

### backlog

- `/backlog-labels [--apply]` syncs `bug`, `enhancement`, `independent` and `priority: *` labels across open tickets. It is a dry run unless `--apply` is passed.
- `/backlog-groom [--close]` judges open tickets against the default branch as relevant, obsolete, duplicate or needs-update, using the `backlog-groom-judge` agent. With `--close` it closes tickets it has evidence for.
- `/backlog-pickup [--count N] [--search "<gh query>"]` keeps N tickets in flight, each through `/ticket-pickup` in its own Conductor workspace. It needs Conductor's MCP tools.
- `backlog/scripts/bug_loop.py` is a plain script, not a skill. It works the `bug` backlog through `pickup_runner.py` until the usage allowance runs low.

### adversarial-review

`/adversarial-review [--base <ref>] [--max-rounds N] [--reviewers a,b,c] [--dry-run] [--no-comment] [--strict-head] [--post-implementation-review | --no-post-implementation-review]` reviews the current branch against its base.

- **Reviewer agents:** `reviewer-generalist`, `reviewer-security`, `reviewer-architecture` (only when architecture docs exist), `reviewer-iac` and `reviewer-iac-ci` (only when Terraform is detected).
- **Round flow:** each round, `meta-critic` merges findings into a deduplicated list tracked in a stable issue ledger. `implement-review` applies the fixes. `post-apply-generalist` checks the fixes for new bugs. The loop ends when it converges or hits the round cap.
- **Internal skills:** `review-loop-controller`, `context-builder`, `implement-review` and `fixture-check` are called by the entry point or used for development. You rarely call them directly.
- **Per-repo config:** `.adversarial-review.yaml` sets the base ref, architecture docs, security path globs, limits and per-reviewer models. Run state goes in `.adversarial-review/`, which is gitignored.

### adversarial-plan-review

`/adversarial-plan-review [--ticket <N>] [--dry-run] [--reviewers <list>] [--allow-large] [--skip-below <loc>]` reviews a plan in phases.

1. An `estimator` agent gates oversized plans.
2. A `reviewer-triage` scan runs first.
3. Specialist reviewers run in parallel: `completeness`, `feasibility`, `risk`, `scope` and `alternatives`.
4. `meta-critic` curates the findings and `plan-reviser` edits the plan.

### cognition

A knowledge wiki in your repo's `docs/cognition/`, with `papers/` and `concepts/` pages, an `index.md` and an append-only `log.md`. See [`cognition/references/CONVENTIONS.md`](cognition/references/CONVENTIONS.md) for the rules.

- `/cognition-init` bootstraps the structure. It is safe to re-run.
- `/cognition-ingest <pdf-path-or-url>` writes or updates a page, cross-references related pages and links it to the codebase.
- `/cognition-query` answers questions from the wiki.
- `/cognition-lint` reports broken links, index gaps and split candidates.
- `/cognition-log [--since <date>]` shows the activity timeline.

Agents: `cognition-ingestor`, `cognition-librarian`, `cognition-linter`.

## Installation

Add the marketplace, then install the plugins you want:

```text
/plugin marketplace add Lubricate-AI/claude-skills
/plugin install ticket-pickup@lubricate-ai-plugins
/plugin install adversarial-review@lubricate-ai-plugins
```

`ticket-pickup` needs `adversarial-review`, `adversarial-plan-review`, `superpowers` and `ponytail` installed alongside it. `epic-pickup` and `backlog` drive `ticket-pickup`.

To use a local checkout instead:

```bash
git clone https://github.com/Lubricate-AI/claude-skills.git ~/claude-skills
```

```text
/plugin marketplace add ~/claude-skills
```

## Updating

Update the marketplace, then the plugins:

```text
/plugin marketplace update lubricate-ai-plugins
/plugin update ticket-pickup@lubricate-ai-plugins
```

For a local checkout, run `git pull` in it. Changes take effect after Claude Code reloads. All six plugins share one version number.

## Repository layout

```text
.claude-plugin/marketplace.json   marketplace definition
<plugin>/.claude-plugin/plugin.json
<plugin>/skills/                  SKILL.md per skill
<plugin>/agents/                  subagent definitions
<plugin>/references/              specs, schemas and templates read by the skills
<plugin>/scripts/                 Python helpers, with tests in scripts/tests
tests/                            cross-plugin invariant tests
```

## Development

Python 3.12+ and [uv](https://docs.astral.sh/uv/) are required.

```bash
make install   # uv sync --dev --locked
make lint      # ruff, typos, yamllint, bandit, pyright
make test      # pytest across every plugin plus tests/
```

Releases are cut by `python-semantic-release` in a daily scheduled run that batches everything merged to `main` since the last tag. Commit subjects and PR titles must follow `<type>(<scope>): <subject>`, where the scope is the plugin directory. Only `feat`, `fix`, `perf` and `refactor` commits trigger a release. See [`CLAUDE.md`](CLAUDE.md) and [`CHANGELOG.md`](CHANGELOG.md).

---
© 2025 Lubricate-AI. All rights reserved.
