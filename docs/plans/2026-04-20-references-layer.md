# References Layer Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Create the shared references layer (`CONVENTIONS.md` and two page templates) that all five cognition skills read from as their single source of truth.

**Architecture:** Three static Markdown files — no code, no tests. `CONVENTIONS.md` defines taxonomy rules, index/log schemas, link conventions, and the repo-awareness rule. `paper.md` and `concept.md` are fill-in-the-blank page templates. All three live under `cognition/references/` and are deployed into a target repo by `/cognition-init`.

**Tech Stack:** Markdown only — no build step, no dependencies.

---

### Task 1: Write `cognition/references/CONVENTIONS.md`

**Files:**
- Create: `cognition/references/CONVENTIONS.md`

**Step 1: Create the file with the taxonomy rules section**

```markdown
# Cognition Plugin — Conventions

## Taxonomy Rules

### Directory layout

```
docs/cognition/
  index.md          ← master index (never delete, append-only log section)
  log.md            ← append-only ingest log
  papers/           ← one file per paper
    <slug>.md
  concepts/         ← one file per concept
    <slug>.md
```

### Slug format

- Lowercase, hyphens only: `attention-is-all-you-need`, `transformer`
- Papers: first-significant-word + year suffix when needed to disambiguate: `attention-2017`
- Concepts: plain noun phrase: `positional-encoding`

### Category splits (8-page threshold)

When `papers/` or `concepts/` exceeds **8 pages**, create a sub-category directory:

```
papers/
  architectures/
  training/
  ...
```

Move related pages into the sub-directory. Update all `[[wikilinks]]` and the index.
```

**Step 2: Append the index format section**

```markdown
## Index Format (`docs/cognition/index.md`)

The index is a Markdown table. One row per tracked artifact. Never delete rows — mark stale entries with a `⚠` prefix in the Title column.

| Column   | Type   | Description |
|----------|--------|-------------|
| Title    | string | Display name (matches `# H1` of the page) |
| Slug     | string | File stem, e.g. `attention-is-all-you-need` |
| Type     | enum   | `paper` \| `concept` |
| Category | string | Sub-directory if categorized, else `—` |
| Added    | date   | ISO-8601 date the entry was first ingested |
| Tags     | list   | Comma-separated keywords |

### Example row

```
| Attention Is All You Need | attention-is-all-you-need | paper | — | 2026-04-20 | transformers, attention |
```
```

**Step 3: Append the log format section**

```markdown
## Log Format (`docs/cognition/log.md`)

The log is append-only. Each ingest event appends one entry block. Never edit or delete past entries.

### Entry schema

```
## YYYY-MM-DD HH:MM — <action>

- **Slug:** `<slug>`
- **Type:** paper | concept
- **Source:** <URL or local path>
- **Summary:** One sentence describing what was added or changed.
```

### Actions

| Action   | Meaning |
|----------|---------|
| `ingest` | New page created |
| `update` | Existing page edited |
| `lint`   | Lint-only run, no page changes |
```

**Step 4: Append the link conventions section**

```markdown
## Link Conventions

### Inter-wiki links

Use `[[wikilink]]` syntax to reference other pages in the knowledge base:

```markdown
See [[transformer]] for the foundational architecture.
See [[attention-is-all-you-need]] for the original paper.
```

The link text is the slug. Readers (and `/cognition-lint`) resolve slugs by looking up `docs/cognition/papers/<slug>.md` or `docs/cognition/concepts/<slug>.md`.

### Codebase references

Use `path/to/file.py:42` (relative to repo root, with optional line number) to point at live source:

```markdown
Implemented in `src/model/attention.py:88`.
```

Never use absolute paths. Line numbers are encouraged but optional.
```

**Step 5: Append the repo-awareness rule section**

```markdown
## Repo-Awareness Rule

When writing **Codebase Connections** sections in any page, you MUST:

1. Run `grep -r "<term>" .` (or equivalent Grep tool call) to find actual occurrences.
2. Only cite files and line numbers that grep confirms exist.
3. If grep finds nothing, write `_No codebase connections found._` — never fabricate references.

**Never** invent file paths, function names, or line numbers. A wrong codebase connection is worse than no connection.
```

**Step 6: Verify the file looks correct**

Open `cognition/references/CONVENTIONS.md` and read through it end-to-end. Check:
- All five sections are present (Taxonomy, Index, Log, Links, Repo-awareness)
- No broken fenced code blocks
- Table columns are pipe-aligned

**Step 7: Commit**

```bash
git add cognition/references/CONVENTIONS.md
git commit -m "docs: add CONVENTIONS.md references layer"
```

---

### Task 2: Write `cognition/references/page-templates/paper.md`

**Files:**
- Create: `cognition/references/page-templates/paper.md`
- Remove: `cognition/references/page-templates/.gitkeep` (the stub placeholder)

**Step 1: Create the paper template**

```markdown
# <Title>

> **Type:** paper  
> **Added:** YYYY-MM-DD  
> **Tags:** tag1, tag2

---

## Summary

_One paragraph. What problem does this paper solve and what is the key contribution?_

## Key Claims

- Claim 1
- Claim 2
- Claim 3

## Methods / Approach

_Describe the method, architecture, or algorithm. Use sub-headings if complex._

## Equations

_LaTeX inline: $equation$. Block: $$equation$$. Omit section if the paper has no notable equations._

## Codebase Connections

_grep-verified references only. Format: `path/to/file.py:42`. If none found, write: "No codebase connections found."_

## Limitations & Assumptions

- Limitation 1
- Assumption 1

## Related Concepts

- [[concept-slug]] — one sentence on the relationship

## Related Papers

- [[paper-slug]] — one sentence on the relationship
```

**Step 2: Remove the placeholder**

```bash
git rm cognition/references/page-templates/.gitkeep
```

**Step 3: Commit**

```bash
git add cognition/references/page-templates/paper.md
git commit -m "docs: add paper page template"
```

---

### Task 3: Write `cognition/references/page-templates/concept.md`

**Files:**
- Create: `cognition/references/page-templates/concept.md`

**Step 1: Create the concept template**

```markdown
# <Concept Name>

> **Type:** concept  
> **Category:** <category or —>  
> **Added:** YYYY-MM-DD  
> **Tags:** tag1, tag2

---

## Definition

_One to three paragraphs. Define the concept precisely. Avoid jargon unless defined inline._

## Codebase Connections

_grep-verified references only. Format: `path/to/file.py:42`. If none found, write: "No codebase connections found."_

## Key Papers

- [[paper-slug]] — one sentence on how this paper relates to or defines this concept

## Related Concepts

- [[concept-slug]] — one sentence on the relationship

## Open Questions

- _What is still unknown or debated about this concept?_
- _What would change our understanding?_
```

**Step 2: Commit**

```bash
git add cognition/references/page-templates/concept.md
git commit -m "docs: add concept page template"
```

---

### Task 4: Final verification

**Step 1: Confirm all three files exist**

```bash
ls cognition/references/
ls cognition/references/page-templates/
```

Expected output:
```
cognition/references/
  CONVENTIONS.md

cognition/references/page-templates/
  concept.md
  paper.md
```

**Step 2: Read each file one more time**

Read `cognition/references/CONVENTIONS.md`, `cognition/references/page-templates/paper.md`, and `cognition/references/page-templates/concept.md` and confirm:
- All sections from Issue #2 checklist are present
- No placeholder text like `TODO` remains
- Fenced code blocks are properly closed
- Wikilink examples use double-bracket syntax

**Step 3: Push and open PR**

```bash
git push -u origin 2-write-references-layer-conventionsmd-and-page-templates
gh pr create \
  --title "feat: write references layer (CONVENTIONS.md + page templates)" \
  --body "Closes #2

## Summary
- Add \`cognition/references/CONVENTIONS.md\` with taxonomy rules, index/log schemas, link conventions, and repo-awareness rule
- Add \`cognition/references/page-templates/paper.md\`
- Add \`cognition/references/page-templates/concept.md\`
- Remove placeholder \`.gitkeep\` from page-templates dir

## Test plan
- [ ] Read CONVENTIONS.md end-to-end and verify all five sections are present
- [ ] Confirm paper.md has all 8 required sections
- [ ] Confirm concept.md has all 6 required sections
- [ ] Confirm no fabricated codebase references appear anywhere

🤖 Generated with [Claude Code](https://claude.com/claude-code)" \
  --base main
```
