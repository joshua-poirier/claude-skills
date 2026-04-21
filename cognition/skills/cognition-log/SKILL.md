---
name: cognition-log
description: Use when the user runs /cognition-log to view the cognition wiki activity timeline. Accepts optional --since <ISO-8601-date> to filter entries. Read-only — makes no file writes.
---

# cognition-log

Display the cognition wiki activity timeline from `docs/cognition/log.md`.

**Announce at start:** "Running cognition-log to display the activity timeline."

## Arguments

| Argument | Format | Description |
|----------|--------|-------------|
| `--since <date>` | ISO 8601 (`YYYY-MM-DD`) | Show only entries on or after this date. Optional. |

## Steps

### Step 1 — Check log exists

Read `docs/cognition/log.md`.

- If the file does not exist, stop and tell the user: "No cognition log found. Run `/cognition-init` to set one up."

### Step 2 — Parse entries

Each entry in the log follows this structure:

```
## YYYY-MM-DD HH:MM — <action>

- **Slug:** `<slug>` or —
- **Type:** paper | concept | —
- **Source:** <URL or local path> or —
- **Summary:** One sentence describing what was added or changed.
```

Field values may be `—` placeholders (as in the initial entry written by `/cognition-init`). Display all field values as-is; strip surrounding backticks from values that are backtick-quoted (e.g. `` `my-slug` `` → `my-slug`).

Parse the file into entry blocks by identifying sections that begin with a heading of the form `## YYYY-MM-DD HH:MM — <action>`.

- Treat only those `## ...` sections as entries.
- Preserve each `## YYYY-MM-DD HH:MM — <action>` heading together with its body so the date/time can be extracted later.
- Discard any preamble or empty block before the first entry (for example, the leading `# Cognition Log` title).

### Step 3 — Apply --since filter (if provided)

If the user passed `--since <date>`:

- Parse the date as `YYYY-MM-DD`.
- For each entry, extract the date portion from its heading (`YYYY-MM-DD`).
- Keep only entries where entry date >= since date.
- If no entries pass the filter, tell the user: "No entries found on or after <date>." and stop.

### Step 4 — Format and display

Print a clean timeline. For each entry (newest first — reverse chronological order):

```
### YYYY-MM-DD HH:MM — <action>
- **Slug:** <slug>
- **Type:** <type>
- **Source:** <source>
- **Summary:** <summary>
```

Separate entries with a blank line.

After all entries, print the count:

```
<N> entries displayed.
```

## Constraints

- **Read-only.** Do not write to any file under any circumstances.
- Do not modify or deduplicate log entries. After applying the optional `--since` filter, you may reverse the remaining entries for display to satisfy Step 4's reverse-chronological output requirement, but do not perform any other reordering.
- Do not infer or synthesize information not present in the log file.
