---
name: cognition-lint
description: Wiki health check — scans docs/cognition/ and reports broken links, index gaps, and split candidates.
---

## When to use

Invoke `/cognition-lint` any time you want a health report on the cognition wiki before or after adding pages. Also invoke it automatically after any `/cognition-ingest` run (once that skill exists).

## Announce

Say: "Running cognition-lint — scanning docs/cognition/ for issues."

## Conventions reference

Before scanning, read `cognition/references/CONVENTIONS.md` so you know the exact rules you are enforcing. Key facts:
- Slug format: lowercase, hyphens only.
- Index columns: Title, Slug, Type, Category, Added, Tags.
- Wikilink resolution: root first, then subdirectories; index Category column is canonical.
- Split threshold: 8 pages per category directory.

## Step 1 — Load the index

Read `docs/cognition/index.md` with the Read tool.

Parse every data row of the Markdown table into a list of records. Skip the header row and any separator row. Each record has the fields: Title, Slug, Type, Category, Added, Tags.

Store two sets derived from the index:
- `index_slugs` — all slug values from the table (including `⚠`-prefixed stale rows).
- `active_index_slugs` — slug values whose Title does NOT start with `⚠`.

If `docs/cognition/index.md` does not exist, immediately report:

> **[CRITICAL]** `docs/cognition/index.md` not found. Create the index before running cognition-lint.

Then stop.

## Step 2 — Enumerate pages on disk

Use the Glob tool with pattern `docs/cognition/papers/**/*.md` to find all paper files.
Use the Glob tool with pattern `docs/cognition/concepts/**/*.md` to find all concept files.

Exclude `docs/cognition/index.md` and `docs/cognition/log.md` from results if they appear.

For each file path, derive the slug by taking the filename stem (the part before `.md`). Store the full set as `disk_slugs`.

Example: `docs/cognition/papers/architectures/transformer.md` → slug `transformer`.

## Step 3 — Check for broken wikilinks

Use the Grep tool to find all wikilinks across the wiki:

- pattern: `\[\[([^\]]+)\]\]`
- path: `docs/cognition/`
- glob: `**/*.md`
- output_mode: `content`

For each match, extract the slug inside `[[...]]`. Resolve it: the link is valid if the slug appears in `disk_slugs`. If not, it is broken.

Collect broken links as:

```
broken_links: list of { file: <path>, slug: <slug> }
```

Deduplicate by (file, slug) pair — the same broken link in the same file counts once.
