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
