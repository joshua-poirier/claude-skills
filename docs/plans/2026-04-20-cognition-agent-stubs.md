# Cognition Agent Stubs Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add three stub agent definition files to `cognition/agents/` documenting each agent's contract without implementing any logic.

**Architecture:** Each agent is a Markdown file with YAML frontmatter (`name`, `description`) followed by structured sections covering calling skill, responsibility, available tools, input contract, output contract, and trigger condition. No code is written — these are handoff-contract stubs only.

**Tech Stack:** Markdown only. No code, no tests, no scripts.

---

## Reference: Stub File Format

Every agent file follows this structure:

```markdown
---
name: <agent-name>
description: <one-line description for skill discovery>
---

# <Agent Name>

**Calling skill:** `/cognition-<skill>`
**Trigger for implementation:** <condition>

## Responsibility

<One paragraph describing what this agent does.>

## Available Tools

- Tool: `<tool-name>` — <why it's needed>

## Input Contract

| Field | Type | Description |
|-------|------|-------------|
| `field` | string | ... |

## Output Contract

| Field | Type | Description |
|-------|------|-------------|
| `field` | string | ... |

## Trigger Condition

<Same as the trigger stated in the frontmatter — spelled out with context.>
```

---

### Task 1: Create `cognition-ingestor.md` stub

**Files:**
- Create: `cognition/agents/cognition-ingestor.md`

**Step 1: Write the file**

Write `cognition/agents/cognition-ingestor.md` with the following content:

```markdown
---
name: cognition-ingestor
description: Cross-page update agent — given a new page and the full index, identify related pages, read and update each, return a summary of changes. Called by /cognition-ingest when cross-page update logic is extracted.
---

# cognition-ingestor

**Calling skill:** `/cognition-ingest`
**Trigger for implementation:** Context window pressure observed during cross-page updates in `/cognition-ingest`.

## Responsibility

When a new page is ingested, related existing pages may need back-references or updated summaries. This agent receives the new page content and the full index, identifies which existing pages are related, reads each one, applies minimal edits (e.g. adding `[[new-slug]]` wikilinks), and returns a structured summary of every change made. Offloading this cross-page work to an agent keeps the calling skill's context window free for the primary ingest task.

## Available Tools

- Tool: `Read` — read existing wiki pages at `docs/cognition/papers/<slug>.md` and `docs/cognition/concepts/<slug>.md`
- Tool: `Edit` — apply targeted edits to existing pages
- Tool: `Grep` — search page content to find mentions of the new slug or related terms

## Input Contract

| Field | Type | Description |
|-------|------|-------------|
| `new_slug` | string | Slug of the newly ingested page (e.g. `attention-is-all-you-need`) |
| `new_type` | enum | `paper` or `concept` |
| `new_page_content` | string | Full Markdown content of the new page |
| `index_rows` | string | Current content of `docs/cognition/index.md` — all rows available for cross-reference scanning |

## Output Contract

| Field | Type | Description |
|-------|------|-------------|
| `updated_pages` | list | List of slug strings that were modified |
| `change_summary` | string | Human-readable bullet list of what changed in each updated page |
| `skipped_pages` | list | Slugs scanned but not modified (no relevant connection found) |

## Trigger Condition

Implement when `/cognition-ingest` cross-page update steps are observed to consume enough context that the primary ingest (parsing, writing the new page, updating the index) risks hitting context window limits. Until then, the calling skill handles cross-page updates inline.
```

**Step 2: Verify the file exists**

Run:
```bash
ls cognition/agents/
```
Expected: `.gitkeep  cognition-ingestor.md`

**Step 3: Commit**

```bash
git add cognition/agents/cognition-ingestor.md
git commit -m "feat: add cognition-ingestor agent stub"
```

---

### Task 2: Create `cognition-librarian.md` stub

**Files:**
- Create: `cognition/agents/cognition-librarian.md`

**Step 1: Write the file**

Write `cognition/agents/cognition-librarian.md` with the following content:

```markdown
---
name: cognition-librarian
description: Multi-hop retrieval agent — traverses [[wikilinks]] across pages to build a richer answer than single-page lookup. Called by /cognition-query once the wiki exceeds ~20 pages.
---

# cognition-librarian

**Calling skill:** `/cognition-query`
**Trigger for implementation:** Wiki reaches approximately 20 pages.

## Responsibility

For queries that require synthesizing information from multiple connected pages, this agent performs multi-hop retrieval by following `[[wikilinks]]` found in each retrieved page. Starting from the most relevant page identified by the calling skill, it reads linked pages transitively (up to a configurable depth), deduplicates, and returns the collected content for synthesis. This is unnecessary when the wiki is small — a flat scan of all pages fits easily in context — but becomes valuable once the wiki is large enough that selective traversal outperforms reading everything.

## Available Tools

- Tool: `Read` — read wiki pages at `docs/cognition/papers/<slug>.md` and `docs/cognition/concepts/<slug>.md`
- Tool: `Read` (index) — read `docs/cognition/index.md` to resolve slugs to file paths via the Category column

## Input Contract

| Field | Type | Description |
|-------|------|-------------|
| `query` | string | The user's original natural-language question |
| `seed_slugs` | list | One or more slugs the calling skill identified as most relevant starting points |
| `max_depth` | integer | Maximum wikilink traversal depth (default: 2) |
| `index_content` | string | Full content of `docs/cognition/index.md` for slug-to-path resolution |

## Output Contract

| Field | Type | Description |
|-------|------|-------------|
| `retrieved_pages` | list | Ordered list of `{ slug, path, content }` objects, most relevant first |
| `traversal_log` | string | Human-readable trace of which links were followed and why |
| `unreachable_slugs` | list | Wikilinks encountered that could not be resolved to a file |

## Trigger Condition

Implement when the cognition wiki reaches approximately 20 pages. Before that threshold, the `/cognition-query` skill reads all pages inline without meaningful context pressure. At ~20 pages, selective multi-hop traversal becomes more efficient and the agent's overhead is justified.
```

**Step 2: Verify the file exists**

Run:
```bash
ls cognition/agents/
```
Expected: `.gitkeep  cognition-ingestor.md  cognition-librarian.md`

**Step 3: Commit**

```bash
git add cognition/agents/cognition-librarian.md
git commit -m "feat: add cognition-librarian agent stub"
```

---

### Task 3: Create `cognition-linter.md` stub

**Files:**
- Create: `cognition/agents/cognition-linter.md`

**Step 1: Write the file**

Write `cognition/agents/cognition-linter.md` with the following content:

```markdown
---
name: cognition-linter
description: Parallelisable lint agent — runs broken-link, orphan, and contradiction checks across wiki pages. Called by /cognition-lint when lint runtime becomes noticeable.
---

# cognition-linter

**Calling skill:** `/cognition-lint`
**Trigger for implementation:** Lint runtime becomes noticeable (user-perceptible delay on a lint run).

## Responsibility

Performs one class of lint check across the full wiki in isolation, making it safe to dispatch multiple instances in parallel. Each invocation receives the full index and all page content, focuses on a single check type (broken links, orphans, or contradictions), and returns structured findings. The calling skill dispatches one agent per check type concurrently and merges results. On a small wiki, running checks inline is fast enough that the agent overhead is not worth it — the stub exists so the calling skill can be written to dispatch agents with a feature flag once the trigger condition is met.

## Available Tools

- Tool: `Read` — read wiki pages and `docs/cognition/index.md`
- Tool: `Grep` — search page content for `[[wikilink]]` patterns, slug references, and contradictory claims

## Input Contract

| Field | Type | Description |
|-------|------|-------------|
| `check_type` | enum | One of `broken-links`, `orphans`, `contradictions` |
| `index_content` | string | Full content of `docs/cognition/index.md` |
| `pages` | list | List of `{ slug, path, content }` objects for all wiki pages |

## Output Contract

| Field | Type | Description |
|-------|------|-------------|
| `check_type` | enum | Echoed back — which check this result covers |
| `findings` | list | List of `{ slug, issue, severity }` objects; empty list if no issues |
| `pages_checked` | integer | Count of pages examined |

## Check Definitions

| Check type | What it detects |
|------------|-----------------|
| `broken-links` | `[[wikilinks]]` in page content whose slug does not appear in `index.md` |
| `orphans` | Pages in `index.md` whose slug is never referenced by any `[[wikilink]]` in other pages |
| `contradictions` | Pages that make conflicting factual claims about the same slug or concept (heuristic: same term, opposite polarity in adjacent sentences) |

## Trigger Condition

Implement when a `/cognition-lint` run takes long enough for the user to notice. On a wiki smaller than ~30 pages, inline sequential checks are fast. Once lint runtime is perceptible, dispatch three parallel agent instances (one per check type) to cut wall-clock time by ~3×.
```

**Step 2: Verify the file exists**

Run:
```bash
ls cognition/agents/
```
Expected: `.gitkeep  cognition-ingestor.md  cognition-librarian.md  cognition-linter.md`

**Step 3: Commit**

```bash
git add cognition/agents/cognition-linter.md
git commit -m "feat: add cognition-linter agent stub"
```

---

### Task 4: Remove `.gitkeep` and commit plan file

The `cognition/agents/` directory now contains real files; `.gitkeep` is no longer needed.

**Step 1: Remove `.gitkeep`**

```bash
git rm cognition/agents/.gitkeep
```

**Step 2: Stage and commit plan + gitkeep removal**

```bash
git add docs/plans/2026-04-20-cognition-agent-stubs.md
git commit -m "chore: remove agents/.gitkeep, add implementation plan"
```

---

## Done

All three agent stubs are in `cognition/agents/`. Each documents its calling skill, responsibility, available tools, input/output contracts, and trigger condition. No implementation was written — these files exist so the calling skills can reference them as the trigger conditions approach.
