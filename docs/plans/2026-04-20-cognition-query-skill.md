# Cognition Query Skill Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Write `cognition/skills/cognition-query/SKILL.md` — a skill that answers user questions by retrieving and synthesizing content from the cognition wiki.

**Architecture:** The skill instructs Claude to orient via the wiki index, read relevant pages, and produce a cited prose answer using `[[slug]]` wikilinks and `path/to/file.py:42` codebase references. Gap detection is optional: if synthesis reveals a missing concept worth capturing, the skill instructs Claude to create a new concept page and update the index.

**Tech Stack:** Markdown skill file (SKILL.md frontmatter + body); no code; references `cognition/references/CONVENTIONS.md` and `cognition/references/page-templates/concept.md`.

---

### Task 1: Create fixture wiki for acceptance testing

The acceptance test requires a minimal `docs/cognition/` wiki to query against. We write stubs now so the skill can be verified in Task 3.

**Files:**
- Create: `docs/cognition/index.md`
- Create: `docs/cognition/concepts/tolles-lawson.md`

**Step 1: Write the failing acceptance test (manual)**

State the expected output before writing anything:

> Invoking `/cognition-query "how is the Tolles-Lawson model implemented in this codebase?"` should return a prose answer that:
> - Cites `[[tolles-lawson]]`
> - Includes a **Sources** section
> - Contains `_No codebase connections found._` (because no real codebase exists here)

This is our acceptance criterion. We cannot automate it yet — write it down and proceed.

**Step 2: Write `docs/cognition/index.md`**

```markdown
# Cognition Wiki Index

| Title | Slug | Type | Category | Added | Tags |
|-------|------|------|----------|-------|------|
| Tolles-Lawson Model | tolles-lawson | concept | — | 2026-04-20 | magnetic compensation, aeromagnetic |
```

**Step 3: Write `docs/cognition/concepts/tolles-lawson.md`**

Use the concept template from `cognition/references/page-templates/concept.md`:

```markdown
# Tolles-Lawson Model

> **Type:** concept
> **Category:** —
> **Added:** 2026-04-20
> **Tags:** magnetic compensation, aeromagnetic

---

## Definition

The Tolles-Lawson model is a linear model for aircraft magnetic compensation in aeromagnetic surveying. It decomposes the aircraft's magnetic interference into permanent, induced, and eddy-current components and expresses each as a linear combination of direction cosines of the geomagnetic field relative to the aircraft body axes.

The model represents the total interference field as:

$$B_{tl} = \sum_{i=1}^{3} c_i \hat{u}_i + \sum_{i=1}^{3}\sum_{j=1}^{3} c_{ij} \hat{u}_i \hat{u}_j + \sum_{i=1}^{3}\sum_{j=1}^{3} c'_{ij} \hat{u}_i \dot{\hat{u}}_j$$

where $\hat{u}_i$ are direction cosines and $c$, $c_{ij}$, $c'_{ij}$ are calibration coefficients fit by least-squares regression.

## Codebase Connections

_No codebase connections found._

## Key Papers

- _No papers ingested yet._

## Related Concepts

- _No related concepts ingested yet._

## Open Questions

- How sensitive are the fitted coefficients to flight maneuver design?
- Does the eddy-current term remain stable across different aircraft?
```

**Step 4: Commit fixtures**

```bash
git add docs/cognition/index.md docs/cognition/concepts/tolles-lawson.md
git commit -m "test: add minimal wiki fixtures for cognition-query acceptance test"
```

---

### Task 2: Write the skill file

**Files:**
- Create: `cognition/skills/cognition-query/SKILL.md`

**Step 1: Write the skill file**

```markdown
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
```

**Step 2: Verify the file renders**

Read the file back and confirm:
- Frontmatter is valid (name, description fields present)
- All four steps are present: Orient, Retrieve, Synthesize, Gap detection
- Citation rules are clear
- Answer format template is present

**Step 3: Commit**

```bash
git add cognition/skills/cognition-query/SKILL.md
git commit -m "feat: implement cognition-query skill"
```

---

### Task 3: Acceptance test

**Step 1: Invoke the skill manually**

Use the `Skill` tool with `skill: cognition:cognition-query` and the prompt:

> "how is the Tolles-Lawson model implemented in this codebase?"

**Step 2: Verify output against acceptance criteria**

Check:
- [ ] Answer cites `[[tolles-lawson]]`
- [ ] Answer includes a **Sources** section listing `[[tolles-lawson]]`
- [ ] Codebase connections section says `_No codebase connections found._` (not fabricated paths)
- [ ] Answer is grounded in the concept page content (linear model, direction cosines, etc.)

**Step 3: If output is wrong, revise `SKILL.md`**

Use `superpowers:systematic-debugging` to identify what instruction was missing or ambiguous, then edit `cognition/skills/cognition-query/SKILL.md` and re-test.

**Step 4: Commit any fixes**

```bash
git add cognition/skills/cognition-query/SKILL.md
git commit -m "fix: clarify cognition-query skill instructions based on acceptance test"
```
