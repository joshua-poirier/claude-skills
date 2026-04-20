# Cognition Plugin — Conventions

## Taxonomy Rules

### Directory layout

    docs/cognition/
      index.md          ← master index (never delete rows)
      log.md            ← append-only ingest log
      papers/           ← one file per paper
        <slug>.md
      concepts/         ← one file per concept
        <slug>.md

### Slug format

- Lowercase, hyphens only: `attention-is-all-you-need`, `transformer`
- Papers: title-based slug (lowercased title words joined with hyphens); append `-YYYY` only when needed to disambiguate collisions: `attention-is-all-you-need`, `attention-is-all-you-need-2017`
- Concepts: plain noun phrase: `positional-encoding`

### Category splits (8-page threshold)

When `papers/` or `concepts/` exceeds **8 pages**, create a sub-category directory:

    papers/
      architectures/
      training/
      ...

Move related pages into the sub-directory. Update all `[[wikilinks]]` and the index.

## Index Format (`docs/cognition/index.md`)

The index is a Markdown table. One row per tracked artifact. Never delete rows — mark stale entries with a `⚠` prefix in the Title column.

| Column   | Type   | Description |
|----------|--------|-------------|
| Title    | string | Display name (matches `# H1` of the page) |
| Slug     | string | File stem, e.g. `attention-is-all-you-need` |
| Type     | enum   | `paper` or `concept` |
| Category | string | Sub-directory if categorized, else `—` |
| Added    | date   | ISO-8601 date the entry was first ingested |
| Tags     | list   | Comma-separated keywords |

### Example row

| Title | Slug | Type | Category | Added | Tags |
|-------|------|------|----------|-------|------|
| Attention Is All You Need | attention-is-all-you-need | paper | — | 2026-04-20 | transformers, attention |

## Log Format (`docs/cognition/log.md`)

The log is append-only. Each ingest event appends one entry block. Never edit or delete past entries.

### Entry schema

    ## YYYY-MM-DD HH:MM — <action>

    - **Slug:** `<slug>`
    - **Type:** paper | concept
    - **Source:** <URL or local path>
    - **Summary:** One sentence describing what was added or changed.

### Actions

| Action   | Meaning |
|----------|---------|
| `ingest` | New page created |
| `update` | Existing page edited |
| `lint`   | Lint-only run, no page changes |

## Link Conventions

### Inter-wiki links

Use `[[wikilink]]` syntax to reference other pages in the knowledge base:

    See [[transformer]] for the foundational architecture.
    See [[attention-is-all-you-need]] for the original paper.

The link text is the slug. Readers (and `/cognition-lint`) resolve slugs by looking up `docs/cognition/papers/<slug>.md` or `docs/cognition/concepts/<slug>.md`. When category subdirectories exist, resolution is recursive — check the root first, then all subdirectories. The index `Category` column is the canonical source of truth for a slug's location.

### Codebase references

Use `path/to/file.py:42` (relative to repo root, with optional line number) to point at live source:

    Implemented in `src/model/attention.py:88`.

Never use absolute paths. Line numbers are encouraged but optional.

## Repo-Awareness Rule

When writing **Codebase Connections** sections in any page, you MUST:

1. Run `grep -r "<term>" .` (or equivalent Grep tool call) to find actual occurrences.
2. Only cite files and line numbers that grep confirms exist.
3. If grep finds nothing, write `_No codebase connections found._` — never fabricate references.

**Never** invent file paths, function names, or line numbers. A wrong codebase connection is worse than no connection.
