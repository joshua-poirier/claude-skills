---
name: adversarial-plan-review
description: Use when the user invokes /adversarial-plan-review or asks to review an implementation plan.
---

## Overview

Full orchestrator for adversarial plan review. Owns all four phases: triage, parallel specialist review, meta-critic curation, and plan revision. Parses arguments → validates plan → resolves ticket context → initialises run state → dispatches all phases in sequence.

**This is a single-round process.** Unlike code review, there is no convergence loop — each reviewer runs exactly once, meta-critic consolidates, and plan-reviser evaluates each finding.

---

## Step 1 — Parse arguments

| Argument | Type | Effect |
|----------|------|--------|
| `<plan-file>` | required positional | Path to the plan markdown file to review |
| `--ticket <number>` | optional | GitHub issue number; fetch context via `gh issue view` |
| `--dry-run` | optional flag | Stop after Phase 3 (no plan edits, no file writes by reviser) |
| `--reviewers <list>` | optional | Comma-separated subset of Phase 2 reviewers to run (e.g. `completeness,risk`) |

Valid `--reviewers` values: `completeness`, `feasibility`, `alternatives`, `scope`, `risk`.

If `--reviewers` is omitted, all five Phase 2 reviewers run.

---

## Step 2 — Validate plan file

Check that `<plan-file>` exists and is readable:

```bash
test -f "<plan-file>"
```

If the file does not exist, **fail immediately** with this exact message:

```
Error: plan file not found: '<plan-file>'
Ensure the path is correct and the file is readable, then retry:
  /adversarial-plan-review <plan-file> [--ticket N] [--dry-run] [--reviewers list]
```

Do not attempt to continue after this failure.

If the file exists, read its full content into memory as `plan.content`.
