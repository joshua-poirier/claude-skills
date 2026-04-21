# Cognition Ingest Skill Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Write `cognition/skills/cognition-ingest/SKILL.md` — the skill that ingests a paper or concept source (PDF or URL) into the `docs/cognition/` wiki, grepping the codebase for connections, updating related pages, and keeping `index.md` and `log.md` consistent.

**Architecture:** A single SKILL.md prompt document that instructs Claude through a 9-step workflow: pre-flight checks, source reading, codebase grepping, page classification + filename derivation, page creation/update, cross-reference updates on related pages, index refresh, and log append. No code or agents — this is a pure instruction skill.

**Tech Stack:** Markdown (SKILL.md), Claude Code Skill system, `cognition/references/CONVENTIONS.md`, `cognition/references/page-templates/paper.md` and `concept.md`

---

### Task 1: Create the skill directory

**Files:**
- Create: `cognition/skills/cognition-ingest/SKILL.md`

**Step 1: Create the directory**

```bash
mkdir -p cognition/skills/cognition-ingest
```

**Step 2: Verify it exists**

```bash
ls cognition/skills/
```
Expected: `cognition-ingest/` appears alongside `.gitkeep`

**Step 3: Commit the empty directory placeholder**

```bash
touch cognition/skills/cognition-ingest/.gitkeep
git add cognition/skills/cognition-ingest/.gitkeep
git commit -m "chore: scaffold cognition-ingest skill directory"
```

---

### Task 2: Write the SKILL.md — Pre-flight and source reading (Steps 1–2)

**Files:**
- Create: `cognition/skills/cognition-ingest/SKILL.md`

This task writes the opening section of the skill: the trigger description, the announcement line, and Steps 1–2 of the workflow.

**Step 1: Write the file with the header and Steps 1–2**

`cognition/skills/cognition-ingest/SKILL.md`:

````markdown
---
name: cognition-ingest
description: Ingest a paper or concept source (PDF path or URL) into docs/cognition/. Grepping the codebase for connections, writes or updates the wiki page, cross-references related pages, and keeps index.md and log.md consistent.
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
````

**Step 2: Verify the file was written correctly**

```bash
head -60 cognition/skills/cognition-ingest/SKILL.md
```
Expected: frontmatter, announce line, and Steps 1–2 present.

---

### Task 3: Write Steps 3–4 — Grep and classify

**Files:**
- Modify: `cognition/skills/cognition-ingest/SKILL.md`

**Step 1: Append Steps 3–4 to the SKILL.md**

Append to the end of `cognition/skills/cognition-ingest/SKILL.md`:

````markdown

### Step 3 — Grep the codebase for connections

For each key term, notation, identifier, or named algorithm extracted in Step 2:

1. Run a Grep tool call: pattern = the term, path = repo root (`.`).
2. Record every hit as `path/to/file:line_number` (relative to repo root, no leading `./`).
3. Deduplicate: if the same file appears for multiple terms, keep the lowest line number per file.
4. These hits and only these hits become the `Codebase Connections` section of the page. Never fabricate references.

If grep finds nothing for any term, the section will read: `_No codebase connections found._`

### Step 4 — Classify and derive filename

**Classify:**
- Source is a research paper with authors, abstract, and citations → `papers/`
- Source is a standalone concept, definition, or technique without a canonical paper → `concepts/`

**Derive slug (per CONVENTIONS.md):**
- Papers: lowercase title words joined with hyphens. Append `-YYYY` only if a file with that slug already exists in `docs/cognition/papers/`.
- Concepts: lowercase noun phrase joined with hyphens.

**Determine file path:**
- Count existing files in the target directory (`papers/` or `concepts/`).
- If the count is ≤ 8, file goes directly in the root: `docs/cognition/papers/<slug>.md` or `docs/cognition/concepts/<slug>.md`.
- If the count exceeds 8, a sub-category directory is required. Ask the user which sub-category applies before continuing.
````

**Step 2: Verify appended content**

```bash
grep -n "Step 3\|Step 4" cognition/skills/cognition-ingest/SKILL.md
```
Expected: both headings appear.

---

### Task 4: Write Steps 5–6 — Page check and write

**Files:**
- Modify: `cognition/skills/cognition-ingest/SKILL.md`

**Step 1: Append Steps 5–6**

Append to the end of `cognition/skills/cognition-ingest/SKILL.md`:

````markdown

### Step 5 — Check for existing page

Use Glob to check whether `<derived-file-path>` already exists.

- **Exists:** This is an update run. Read the existing page. Note which sections have content and which are stubs. Preserve user-written content in Open Questions; refresh all auto-generated sections (Summary, Key Claims, Methods, Codebase Connections, Related Concepts/Papers).
- **Does not exist:** This is a new ingest. Proceed to Step 6 with a blank template.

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
| `Key Papers` (concepts) | Leave as stub `_To be populated._` unless obvious from source |
| `Related Concepts` | Leave as stub — Step 7 will populate |
| `Related Papers` | Leave as stub — Step 7 will populate |
| `Open Questions` | 2–3 questions that remain open or debated |

Write the completed page to the derived file path.
````

**Step 2: Verify**

```bash
grep -n "Step 5\|Step 6" cognition/skills/cognition-ingest/SKILL.md
```
Expected: both headings appear.

---

### Task 5: Write Step 7 — Cross-reference related pages

**Files:**
- Modify: `cognition/skills/cognition-ingest/SKILL.md`

**Step 1: Append Step 7**

Append to the end of `cognition/skills/cognition-ingest/SKILL.md`:

````markdown

### Step 7 — Update related pages (cross-references)

Identify up to 5 existing pages that are topically related to the ingested source:

1. Read `docs/cognition/index.md` to get the list of all slugs.
2. For each existing page, compare its tags and title against the new page's tags and title.
3. Select the top 5 most related pages (fewest needed — skip if no meaningful relationship exists).

For each selected related page:
1. Read the page.
2. Determine the relationship direction:
   - The new page is a paper → add a `[[new-slug]]` entry to the related page's `Related Papers` section (if it exists) or `Key Papers` section (for concepts).
   - The new page is a concept → add a `[[new-slug]]` entry to the related page's `Related Concepts` section.
3. Write one sentence describing the relationship.
4. Write the updated related page back to disk.

Format for each added cross-reference entry:
```
- [[new-slug]] — one sentence on the relationship
```

Do not duplicate entries. If the related page already references the new slug, skip it.
````

**Step 2: Verify**

```bash
grep -n "Step 7" cognition/skills/cognition-ingest/SKILL.md
```
Expected: heading appears.

---

### Task 6: Write Steps 8–9 — Index and log updates

**Files:**
- Modify: `cognition/skills/cognition-ingest/SKILL.md`

**Step 1: Append Steps 8–9 and closing notes**

Append to the end of `cognition/skills/cognition-ingest/SKILL.md`:

````markdown

### Step 8 — Refresh index.md

File: `docs/cognition/index.md`

**If index.md does not exist**, create it with this header:

```markdown
# Cognition Index

| Title | Slug | Type | Category | Added | Tags |
|-------|------|------|----------|-------|------|
```

**New ingest:** Append a new row to the table. Maintain alphabetical order within each type group (all papers together, all concepts together). Row format:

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
## YYYY-MM-DD HH:MM — ingest

- **Slug:** `<slug>`
- **Type:** paper | concept
- **Source:** <URL or local path>
- **Summary:** One sentence describing what was added.
```

Use today's date and the current time (approximate is fine).

---

## Notes

- Steps 1–9 must run in order. Do not skip steps.
- The `Codebase Connections` section is the only section that requires grep. Never write a file path in that section without confirming it with a Grep tool call.
- Step 7 (cross-page updates) is inline for now. A future `cognition-ingestor` sub-agent will take over this step.
- If the source is ambiguous (could be paper or concept), ask the user before classifying.
````

**Step 2: Verify the full skill reads cleanly end-to-end**

```bash
wc -l cognition/skills/cognition-ingest/SKILL.md
```
Expected: ~130–200 lines.

```bash
grep -n "^### Step" cognition/skills/cognition-ingest/SKILL.md
```
Expected: Steps 1 through 9 all appear.

---

### Task 7: Remove the .gitkeep placeholder and commit

**Files:**
- Delete: `cognition/skills/cognition-ingest/.gitkeep`

**Step 1: Remove the placeholder**

```bash
git rm cognition/skills/cognition-ingest/.gitkeep
```

**Step 2: Stage and commit the skill**

```bash
git add cognition/skills/cognition-ingest/SKILL.md docs/plans/2026-04-20-cognition-ingest-skill.md
git commit -m "feat: implement /cognition-ingest skill (issue #4)"
```

**Step 3: Verify the commit**

```bash
git show --stat HEAD
```
Expected: `SKILL.md` and the plan file appear in the diff; `.gitkeep` is deleted.
