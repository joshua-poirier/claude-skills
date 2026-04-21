---
name: cognition-query
description: Answer a user question by retrieving and synthesizing content from the cognition wiki. Use when the user asks about a concept, paper, or implementation tracked in docs/cognition/.
---

# Cognition Query

## Overview

Retrieve relevant wiki pages and synthesize a cited answer. Ground every claim in wiki content — never answer from general knowledge alone.

## Steps

### 1. Orient

Read `docs/cognition/index.md`.

- If the file does not exist, stop and tell the user: "No cognition wiki found. Run `/cognition-init` to set one up."
- Scan the Title, Slug, Type, Category, and Tags columns to identify pages relevant to the query.

### 2. Retrieve

Read each relevant page in full. Pages live at:

- `docs/cognition/concepts/<slug>.md`
- `docs/cognition/papers/<slug>.md`

If a Category column value is set (not `—`), the path is:

- `docs/cognition/concepts/<category>/<slug>.md`
- `docs/cognition/papers/<category>/<slug>.md`

Read all identified pages before synthesizing.

### 3. Synthesize

Write a prose answer grounded in the retrieved pages.

**Citation rules:**
- Cite wiki pages inline with `[[slug]]` — e.g. "as described in [[tolles-lawson]]".
- Cite codebase locations with `path/to/file.py:42` (relative to repo root).
- Only cite codebase paths that appear in a page's **Codebase Connections** section and were grep-verified when that page was written. Never invent paths.
- If no relevant pages exist, say so clearly and suggest the user run `/cognition-ingest` to add content.

**Answer format:**

```
<prose answer with inline [[slug]] citations>

---

**Sources**
- [[slug-one]] — one-sentence reminder of what this page covers
- [[slug-two]] — one-sentence reminder of what this page covers
```

### 4. Gap detection (optional)

If your synthesis reveals a concept that:
- Is clearly relevant to the query, AND
- Does not have its own page in the wiki

…then create a stub concept page using the template at `cognition/references/page-templates/concept.md` and add a row to `docs/cognition/index.md`.

**Only do this when the concept is substantive enough to warrant its own page.** Do not create pages for every passing mention.

After creating the page, note it at the end of your answer:

> _New concept page created: [[new-slug]]_
