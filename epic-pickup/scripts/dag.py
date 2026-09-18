"""Deterministic DAG-derivation step for /epic-pickup: parses an epic's
children into a dependency graph (via each child's own "Blocked By:" line
and/or the epic's "## Wave / dependency structure" table), topologically
sorts them into one linear order, and validates that a --tickets subset
selection is closed under dependency. A fixed parsing/graph algorithm with
no model judgment, so — like ticket-pickup/scripts/ticket_read.py (T4,
issue #431) — it runs as a plain script rather than a sub-agent dispatch."""

import re
from dataclasses import dataclass

_CHECKLIST_RE = re.compile(r"^- \[[ xX]\][ \t]*#(\d+)[ \t]*(.*)$", re.MULTILINE)
_LABEL_RE = re.compile(r"^([A-Za-z]{1,4}\d+)\b")
_BLOCKED_BY_RE = re.compile(r"(?im)^blocked by:[ \t]*(\S.*)$")
_ISSUE_REF_RE = re.compile(r"#(\d+)")
_WAVE_NUM_RE = re.compile(r"(\d+)")
_SEPARATOR_RE = re.compile(r"^[\s:|-]+$")


@dataclass
class Child:
    number: int
    label: str | None
    position: int  # order listed in the epic's checklist — tie-break input


def parse_children(epic_body: str) -> list[Child]:
    """Parse every `- [ ] #NNN <description>` checklist line in the epic
    body, regardless of which heading it sits under — matches this repo's
    actual convention (e.g. epic #427's "## Sub-issues" section; the epic
    issue template itself calls the same field "Planned child issues", so
    heading text is not a reliable anchor). `label` is the short leading
    token of the description (e.g. "T4" from "T4 — deterministic mechanical
    steps"), used to resolve Waves-table "Depends on" cells that reference
    tickets by label instead of issue number. Lines that deviate from the
    exact `- [ ] #NNN` / `- [x] #NNN` spacing are silently skipped, not
    raised. Duplicate labels across children are not deduped here; a caller
    building a label_to_number map from these results resolves to whichever
    entry it processes last."""
    children: list[Child] = []
    for position, match in enumerate(_CHECKLIST_RE.finditer(epic_body)):
        number = int(match.group(1))
        rest = match.group(2).strip()
        label_match = _LABEL_RE.match(rest)
        label = label_match.group(1) if label_match else None
        children.append(Child(number=number, label=label, position=position))
    return children


def parse_blocked_by(ticket_body: str) -> list[int] | None:
    """Parse a `Blocked By: #12, #15` line from a child ticket's own body.
    Returns None when no such line exists — the caller must not treat that
    as "zero dependencies" (that would silently drop real edges expressed
    only in the epic's Waves table); None means "no per-ticket edge info,
    fall back to the Waves table or to zero deps if that's absent too"."""
    match = _BLOCKED_BY_RE.search(ticket_body)
    if match is None:
        return None
    return [int(n) for n in _ISSUE_REF_RE.findall(match.group(1))]


def parse_waves_table(
    epic_body: str, label_to_number: dict[str, int]
) -> dict[int, tuple[int, list[int]]]:
    """Parse a markdown table under a heading containing "wave" (case
    insensitive) — this repo's convention is "## Wave / dependency
    structure" (see epic #427) with `Wave`, `Ticket`, and `Depends on`
    columns; header names are matched by substring so minor wording
    differences don't break parsing. Returns
    {ticket_number: (wave_number, [dependency_issue_numbers])}. A
    "Depends on" cell may reference dependencies by issue number (#NNN) or
    by label (resolved via label_to_number, built by the caller from
    parse_children()); an unresolvable label is skipped, not raised — this
    table is a secondary/tie-break source, `Blocked By` lines are
    authoritative for edges. If two rows resolve to the same ticket number,
    the later row overwrites the earlier one (last write wins)."""
    lines = epic_body.splitlines()
    table_start = None
    for i, line in enumerate(lines):
        if line.strip().startswith("#") and "wave" in line.lower():
            table_start = i + 1
            break
    if table_start is None:
        return {}

    table_lines: list[str] = []
    for line in lines[table_start:]:
        stripped = line.strip()
        if stripped.startswith("|"):
            table_lines.append(stripped)
        elif table_lines:
            break
        elif stripped.startswith("#"):
            break
    if len(table_lines) < 2:
        return {}

    header_cells = [c.strip().lower() for c in table_lines[0].strip("|").split("|")]

    def find_col(*needles: str) -> int | None:
        for i, cell in enumerate(header_cells):
            if any(needle in cell for needle in needles):
                return i
        return None

    wave_col = find_col("wave")
    ticket_col = find_col("ticket", "issue")
    depends_col = find_col("depend")
    if wave_col is None or ticket_col is None or depends_col is None:
        return {}

    # Skip the header row, and the markdown separator row (`|---|---|`) only
    # if one is actually present — a table missing it would otherwise have
    # its first real data row mistaken for the separator and dropped.
    has_separator = (
        len(table_lines) > 1 and _SEPARATOR_RE.match(table_lines[1]) is not None
    )
    data_start = 2 if has_separator else 1
    result: dict[int, tuple[int, list[int]]] = {}
    for row in table_lines[data_start:]:
        cells = [c.strip() for c in row.strip("|").split("|")]
        if len(cells) <= max(wave_col, ticket_col, depends_col):
            continue
        wave_match = _WAVE_NUM_RE.search(cells[wave_col])
        if wave_match is None:
            continue
        wave = int(wave_match.group(1))

        ticket_number = None
        issue_match = _ISSUE_REF_RE.search(cells[ticket_col])
        if issue_match:
            ticket_number = int(issue_match.group(1))
        else:
            label_match = _LABEL_RE.match(cells[ticket_col].strip())
            if label_match:
                ticket_number = label_to_number.get(label_match.group(1))
        if ticket_number is None:
            continue

        deps: list[int] = []
        depends_text = cells[depends_col]
        if depends_text.lower().strip() not in ("", "none", "-"):
            for token in re.split(r"[,\s]+", depends_text):
                token = token.strip()
                if not token:
                    continue
                if token.startswith("#"):
                    deps.append(int(token[1:]))
                elif token in label_to_number:
                    deps.append(label_to_number[token])
        result[ticket_number] = (wave, deps)
    return result
