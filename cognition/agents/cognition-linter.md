---
name: cognition-linter
description: Parallelisable lint agent — runs broken-link, orphan, and contradiction checks across wiki pages. Called by /cognition-lint when lint runtime becomes noticeable.
---

# cognition-linter

**Calling skill:** `/cognition-lint`
**Trigger for implementation:** Lint runtime becomes noticeable (user-perceptible delay on a lint run).

## Responsibility

Performs one class of lint check across the full wiki in isolation, making it safe to dispatch multiple instances in parallel. Each invocation receives the full index and all page content, focuses on a single check type (broken links, orphans, or contradictions), and returns structured findings. The calling skill dispatches one agent per check type concurrently and merges results. On a small wiki, running checks inline is fast enough that the agent overhead is not worth it — the stub exists so the calling skill can be written to dispatch agents with a feature flag once the trigger condition is met.

## Available Tools

- Tool: `Read` — read wiki pages and `docs/cognition/index.md`
- Tool: `Grep` — search page content for `[[wikilink]]` patterns, slug references, and contradictory claims

## Input Contract

| Field | Type | Description |
|-------|------|-------------|
| `check_type` | enum | One of `broken-links`, `orphans`, `contradictions` |
| `index_content` | string | Full content of `docs/cognition/index.md` |
| `pages` | list | List of `{ slug, path, content }` objects for all wiki pages |

## Output Contract

| Field | Type | Description |
|-------|------|-------------|
| `check_type` | enum | Echoed back — which check this result covers |
| `findings` | list | List of `{ slug, issue, severity }` objects; empty list if no issues |
| `pages_checked` | integer | Count of pages examined |

## Check Definitions

| Check type | What it detects |
|------------|-----------------|
| `broken-links` | `[[wikilinks]]` in page content whose slug does not appear in `index.md` |
| `orphans` | Pages in `index.md` whose slug is never referenced by any `[[wikilink]]` in other pages |
| `contradictions` | Pages that make conflicting factual claims about the same slug or concept (heuristic: same term, opposite polarity in adjacent sentences) |

## Trigger Condition

Implement when a `/cognition-lint` run takes long enough for the user to notice. On a wiki smaller than ~30 pages, inline sequential checks are fast. Once lint runtime is perceptible, dispatch three parallel agent instances (one per check type) to cut wall-clock time by ~3×.
