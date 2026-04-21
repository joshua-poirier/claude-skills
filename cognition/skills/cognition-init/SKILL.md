---
name: cognition-init
description: One-time bootstrap — creates docs/cognition/ wiki structure in the current repo. Safe to re-run; skips files that already exist.
---

# cognition-init

Bootstrap the `docs/cognition/` knowledge wiki in the current repository.

**Announce at start:** "Running cognition-init to bootstrap docs/cognition/."

## When to use

Run this once in a repo that has no `docs/cognition/` directory yet. After it completes, the repo is ready for `/cognition-ingest`.

## Idempotency contract

Every file-creation step MUST check whether the file already exists before writing it. If it exists, skip it and print a one-line notice: `skip: <path> already exists`. Never overwrite existing files.

## Steps

### Step 1 — Create directory tree

Use the Bash tool to create the required directories. Skip directories that already exist (mkdir -p is safe):

```bash
mkdir -p docs/cognition/papers
mkdir -p docs/cognition/concepts
```

Verify:
```bash
ls docs/cognition/
```
Expected: `concepts/  papers/`

### Step 2 — Deploy CONVENTIONS.md

**Source:** `<plugin-root>/references/CONVENTIONS.md`
**Destination:** `docs/cognition/CONVENTIONS.md`

The plugin root is the parent of `skills/`. This file lives at `<plugin-root>/skills/cognition-init/SKILL.md`, so resolve `<plugin-root>` by going up two directories from this file's directory (`cognition/skills/cognition-init/` → `cognition/skills/` → `cognition/`).

1. Check if `docs/cognition/CONVENTIONS.md` already exists.
   - If yes: print `skip: docs/cognition/CONVENTIONS.md already exists` and continue.
2. Read `<plugin-root>/references/CONVENTIONS.md` using the Read tool.
3. Write the content to `docs/cognition/CONVENTIONS.md` using the Write tool.
4. Confirm: `ls docs/cognition/` should show `CONVENTIONS.md`.

### Step 3 — Deploy page templates

**Sources:**
- `<plugin-root>/references/page-templates/paper.md`
- `<plugin-root>/references/page-templates/concept.md`

**Destinations:**
- `docs/cognition/page-templates/paper.md`
- `docs/cognition/page-templates/concept.md`

For each template file:
1. Run `mkdir -p docs/cognition/page-templates` (safe, idempotent).
2. Check if the destination file already exists.
   - If yes: print `skip: <destination> already exists` and continue.
3. Read the source using the Read tool.
4. Write to the destination using the Write tool.

### Step 4 — Write skeleton index.md

**Destination:** `docs/cognition/index.md`

1. Check if `docs/cognition/index.md` already exists.
   - If yes: print `skip: docs/cognition/index.md already exists` and continue.
2. Write the following content exactly (no data rows, only header and separator):

```markdown
# Cognition Index

| Title | Slug | Type | Category | Added | Tags |
|-------|------|------|----------|-------|------|
```

### Step 5 — Write log.md

**Destination:** `docs/cognition/log.md`

1. Check if `docs/cognition/log.md` already exists.
   - If yes: print `skip: docs/cognition/log.md already exists` and continue.
2. Get the current date and time in `YYYY-MM-DD HH:MM` format (e.g. `2026-04-20 14:30`).
3. Write the following content, substituting the actual timestamp:

```markdown
# Cognition Log

## YYYY-MM-DD HH:MM — init

- **Slug:** —
- **Type:** —
- **Source:** —
- **Summary:** Wiki bootstrapped by cognition-init.
```

### Step 6 — mkdocs.yml nav check

1. Check if `mkdocs.yml` exists at the repo root.
   - If it does not exist: skip this step entirely.
2. If `mkdocs.yml` exists, read it and search for `docs/cognition` or `cognition/` in the `nav:` block.
3. If **neither** `docs/cognition` **nor** `cognition/` is found in the nav, print the following reminder to the user:

> **Action required:** `mkdocs.yml` was found but `docs/cognition/` (or `cognition/`) is not in its `nav:` section.
> Add an entry like the following to your `mkdocs.yml` nav:
>
> ```yaml
> nav:
>   # paths are relative to the docs/ directory
>   - Cognition:
>       - Index: cognition/index.md
>       - Log: cognition/log.md
> ```

4. If `docs/cognition` or `cognition/` is already in the nav, print `ok: docs/cognition already present in mkdocs.yml nav`.

## Completion

After all steps finish, print a summary table of what was created vs skipped:

| File | Status |
|------|--------|
| `docs/cognition/` | created / skipped |
| `docs/cognition/papers/` | created / skipped |
| `docs/cognition/concepts/` | created / skipped |
| `docs/cognition/page-templates/` | created / skipped |
| `docs/cognition/CONVENTIONS.md` | created / skipped |
| `docs/cognition/page-templates/paper.md` | created / skipped |
| `docs/cognition/page-templates/concept.md` | created / skipped |
| `docs/cognition/index.md` | created / skipped |
| `docs/cognition/log.md` | created / skipped |

Then print: `cognition-init complete. Run /cognition-ingest to add your first paper or concept.`
