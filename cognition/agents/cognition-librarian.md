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
