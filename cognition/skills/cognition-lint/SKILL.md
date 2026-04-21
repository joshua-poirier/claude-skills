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
