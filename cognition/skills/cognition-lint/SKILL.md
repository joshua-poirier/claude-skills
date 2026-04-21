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

## Step 4 — Index integrity checks

### 4a — Pages missing from the index

Compute: `missing_from_index = disk_slugs − active_index_slugs`

These are pages that exist on disk but have no active row in the index. They need to be ingested or the stale `⚠` row needs to be resolved.

### 4b — Orphaned index entries

Compute: `orphaned_entries = active_index_slugs − disk_slugs`

These are active index rows that point to pages that do not exist on disk. The page was likely deleted without updating the index. They should be marked with `⚠` in the Title column.

## Step 5 — Category split threshold

For each category directory under `docs/cognition/papers/` and `docs/cognition/concepts/`, count the number of `.md` files directly within it (non-recursive — only the immediate directory level).

Include the root directories themselves (`papers/` and `concepts/`) as categories with their own counts.

Flag any category where count ≥ 6 (approaching the 8-page threshold):

- `split_candidates`: list of `{ category: <path>, count: <n> }`

Severity levels:
- count = 8 or more → **[HIGH]** already at or past threshold, split required
- count 6–7 → **[MEDIUM]** approaching threshold, plan a split soon

> **Note (future):** `cognition_graph.py` (see issue #7) will enhance this detection by analyzing link density between pages to suggest semantically coherent sub-categories rather than arbitrary splits.

## Step 6 — Best-effort contradiction detection

This check is heuristic and may produce false positives. Apply judgment.

Parse tags using these rules:
- Use only the index Tags column; do not infer tags from page content or file paths.
- Split the cell on commas.
- Trim leading/trailing whitespace from each tag.
- Normalize tags to lowercase for comparison.
- Discard empty tags and the placeholder value `—`.
- A page participates in this step only if it has an active index row and at least one parsed tag.
- Pages found on disk but missing from the index are treated as having no tags and are excluded from pair generation.

For every pair of participating pages that share at least one parsed tag:

1. Read both pages with the Read tool.
2. Look for contradictory claims — sentences that assert opposite things about the same concept. Common signals: one page says "X increases Y" while another says "X decreases Y", or one page defines a term differently than another.
3. If you find a likely contradiction, record it.

- `contradictions`: list of `{ page_a: <slug>, page_b: <slug>, description: <one sentence> }`

Skip this check if there are more than 30 page pairs — note the skip in the output and recommend running `cognition_graph.py` (issue #7) for scalable analysis.

> **Note (future):** The `cognition-linter` sub-agent (see issue #9) will eventually parallelize this scan across page pairs, making it feasible for large wikis.

## Step 7 — Format and emit the punch list

Emit a report in the conversation using this structure:

```markdown
## Cognition Wiki Health Report

> Scanned: docs/cognition/ | Pages on disk: N | Index entries: M | Date: YYYY-MM-DD

---

### [CRITICAL] Broken wikilinks

| File | Broken link |
|------|-------------|
| `path/to/file.md` | `[[slug]]` |

_(empty table → no broken links found)_

---

### [HIGH] Orphaned index entries (active rows with no page on disk)

- `slug-a` — listed in index under Category X, file not found

_(none → all active index rows have corresponding files)_

---

### [HIGH] Pages on disk missing from index

- `slug-b` — found at `papers/slug-b.md`, not in index

_(none → all disk pages are indexed)_

---

### [HIGH / MEDIUM] Category split candidates

| Category | Page count | Severity |
|----------|-----------|----------|
| `papers/architectures/` | 9 | HIGH — split required |
| `concepts/` | 7 | MEDIUM — approaching threshold |

_(none → all categories within threshold)_

---

### [LOW] Possible contradictions (best-effort)

- **`slug-a` vs `slug-b`:** slug-a says attention is O(n²); slug-b says attention is O(n log n).

_(none found, or check skipped — see note in Step 6)_

---

### Summary

| Severity | Issues |
|----------|--------|
| CRITICAL | N |
| HIGH | N |
| MEDIUM | N |
| LOW | N |
| **Total** | **N** |
```

After the report, append to `docs/cognition/log.md`. If `log.md` does not exist, create it (a fresh wiki has no log yet — this lint run is the first entry). Do not emit a warning; simply create the file and write the entry.

```
## YYYY-MM-DD HH:MM — lint

- **Slug:** —
- **Type:** —
- **Source:** /cognition-lint
- **Summary:** Lint run completed. Found X critical, Y high, Z medium, W low issues.
```
