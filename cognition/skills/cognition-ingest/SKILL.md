---
name: cognition-ingest
description: Ingest a paper or concept source (PDF path or URL) into docs/cognition/. Greps the codebase for connections, writes or updates the wiki page, cross-references related pages, and keeps index.md and log.md consistent.
---

**Announce at start:** "I'm using the cognition-ingest skill to ingest [source] into the knowledge base."

## Workflow

### Step 1 — Pre-flight

1. Check that `docs/cognition/` exists. If it does not, stop and tell the user:
   > `docs/cognition/` not found. Please run `/cognition-init` first to initialize the knowledge base.
2. Read `cognition/references/CONVENTIONS.md` in full.
3. Read `docs/cognition/index.md` if it exists (may not exist on a fresh install — treat as empty).

### Step 2 — Read the source

The skill argument is either a local file path (e.g. `path/to/paper.pdf`) or a URL.

- **Local PDF:** Use the Read tool on the provided path. If the file does not exist, stop and tell the user the path was not found.
- **URL:** Use WebFetch to retrieve the content.

Extract:
- Title of the paper or concept
- Abstract / summary
- Key terms, notation, identifiers, and named algorithms (collect these for Step 3)
- Authors and year (papers only)
- Tags: 3–6 lowercase keywords that characterize the content

### Step 3 — Grep the codebase for connections

For each key term, notation, identifier, or named algorithm extracted in Step 2:

1. Run a Grep tool call: pattern = the term, path = repo root (`.`), excluding the `docs/cognition/` directory.
2. Record every hit as `path/to/file:line_number` (relative to repo root, no leading `./`).
3. Deduplicate only exact duplicate hits: if the same `path/to/file:line_number` appears across multiple terms, keep one copy. Preserve distinct line numbers within the same file.
4. These hits and only these hits become the `Codebase Connections` section of the page. Never fabricate references.

If grep finds nothing for any term, the section will read: `_No codebase connections found._`

### Step 4 — Classify and derive filename

**Classify:**
- Source is a research paper with authors, abstract, and citations → `papers/`
- Source is a standalone concept, definition, or technique without a canonical paper → `concepts/`

**Derive slug (per CONVENTIONS.md):**
- Papers: lowercase title words joined with hyphens.
- Concepts: lowercase noun phrase joined with hyphens.

**Resolve existing page by slug:**
1. Look up the base slug in `docs/cognition/index.md` (canonical location per CONVENTIONS.md). If found, that resolved path is authoritative — carry it into Step 5.
2. If not in the index, use Glob on `docs/cognition/**/<slug>.md` as a fallback.
3. For papers only: append `-YYYY` to the slug only when creating a **new** page and the base slug is already in use (found via index or glob above).

**Determine file path (new pages only — skip if Step 4 resolved an existing page):**
- First, check `docs/cognition/index.md`: if any entries for the target type have a `Category` value other than `—`, a sub-category directory is required. Use a matching category if clear from the source; otherwise ask the user which sub-category applies before continuing.
- Fallback (index missing or no categorized entries for the target type): count `.md` files recursively under the target directory. If the count exceeds 8 or sub-category directories already exist, ask the user which sub-category applies.
- Otherwise, file goes directly in the root: `docs/cognition/papers/<slug>.md` or `docs/cognition/concepts/<slug>.md`.
- Note: moving existing files into sub-directories is a separate maintenance task outside the scope of ingest.

### Step 5 — Check for existing page

Use the resolution from Step 4:

- **Existing page resolved (from index or Glob in Step 4):** This is an update run. Read the existing page at the resolved path. Note which sections have content and which are stubs. Preserve user-written content in Open Questions; refresh all auto-generated sections (Summary, Definition, Key Claims, Methods/Approach, Equations, Codebase Connections, Limitations & Assumptions, Key Papers, Related Concepts, Related Papers).
- **No existing page resolved:** This is a new ingest. Proceed to Step 6.

### Step 6 — Write the page

Select the template based on classification:
- Paper → `cognition/references/page-templates/paper.md`
- Concept → `cognition/references/page-templates/concept.md`

Read the template, then fill every section:

| Section | Source |
|---------|--------|
| Title (`# H1`) | Full title from the source |
| `Type` metadata | `paper` or `concept` |
| `Category` metadata | Sub-directory name, or `—` if in root |
| `Added` metadata | Today's date (ISO-8601) |
| `Tags` metadata | Comma-separated keywords from Step 2 |
| `Summary` (papers) | One paragraph: problem the paper solves + key contribution |
| `Definition` (concepts) | 1–3 paragraphs defining the concept precisely |
| `Key Claims` (papers) | Bullet list of central contributions |
| `Methods / Approach` (papers) | Architecture or algorithm description |
| `Equations` (papers) | LaTeX equations if any; omit section if none |
| `Codebase Connections` | Grep hits from Step 3 only |
| `Limitations & Assumptions` (papers) | Known limitations from the paper |
| `Key Papers` (concepts) | Leave the template placeholder bullet `- _[[paper-slug]] — ..._` unless obvious from source |
| `Related Concepts` | Leave as stub — Step 7 will populate |
| `Related Papers` | Leave as stub — Step 7 will populate |
| `Open Questions` | New ingest: generate 2–3 questions that remain open or debated; if the template does not already include an `Open Questions` section, add that heading before writing the page. Update: preserve existing content per Step 5. |

Write the completed page to the derived file path.

### Step 7 — Update related pages (cross-references)

Identify up to 5 existing pages that are topically related to the ingested source:

1. Read `docs/cognition/index.md` to get the list of all slugs, types, and tags.
2. Score each existing page: count how many of its tags overlap with the new page's tags. Use title-word overlap as a tiebreaker.
3. Select up to 5 pages with a score ≥ 1. Do not force 5 — include only those with a clear topical relationship.

For each selected related page:
1. Resolve the page path: use Glob on `docs/cognition/**/<slug>.md` to find the file. If not found, skip that page.
2. Read the page.
3. Determine the relationship direction:
   - The new page is a **paper** → if the related page is a **concept**, add a `[[new-slug]]` entry under its `Key Papers` section, replacing the placeholder bullet (`- _[[paper-slug]] — ..._`) if present. If the related page is a **paper**, add the entry to its `Related Papers` section. If the needed section does not exist, skip that page.
   - The new page is a **concept** → add a `[[new-slug]]` entry to the related page's `Related Concepts` section. If the section does not exist, skip that page.
4. Write one sentence describing the relationship.
5. Write the updated related page back to disk.

Format for each added cross-reference entry:
```
- [[new-slug]] — one sentence on the relationship
```

Do not duplicate entries. If the related page already references the new slug, skip it.

### Step 8 — Refresh index.md

File: `docs/cognition/index.md`

**If index.md does not exist**, create it with this header:

```markdown
# Cognition Index

| Title | Slug | Type | Category | Added | Tags |
|-------|------|------|----------|-------|------|
```

**New ingest:** Append a new row to the table. Maintain alphabetical order by Slug within each type group. List all papers first, then all concepts. Row format:

```
| <Title> | <slug> | <paper|concept> | <category or —> | <YYYY-MM-DD> | <tag1, tag2> |
```

**Update:** Find the existing row by slug and update the Tags column if tags changed. Never delete rows. Mark stale entries with a `⚠` prefix in the Title column only when explicitly instructed.

### Step 9 — Append to log.md

File: `docs/cognition/log.md`

**If log.md does not exist**, create it with this header:

```markdown
# Cognition Ingest Log
```

Append one entry block. Use action `ingest` for new pages, `update` for existing pages:

```markdown
## YYYY-MM-DD HH:MM — <action>

- **Slug:** `<slug>`
- **Type:** paper | concept
- **Source:** <URL or local path>
- **Summary:** One sentence describing what was added or changed.
```

Use today's date and the current time (approximate is fine).

---

## Notes

- Steps 1–9 must run in order. Do not skip steps.
- The `Codebase Connections` section is the only section that requires grep. Never write a file path in that section without confirming it with a Grep tool call.
- Step 7 (cross-page updates) is inline for now. A future `cognition-ingestor` sub-agent will take over this step.
- If the source is ambiguous (could be paper or concept), ask the user before classifying.
- If WebFetch fails (error status or empty body), stop and report the failure to the user before proceeding.
