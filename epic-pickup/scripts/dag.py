"""Deterministic DAG-derivation step for /epic-pickup: reads an epic's
children into a dependency graph (native GitHub sub-issues and "blocked by"
issue dependencies first; falling back to `- [ ] #NNN` checklist lines,
each child's own "Blocked By:" line, and/or the epic's "## Wave /
dependency structure" table for epics that predate native links), topologically
sorts them into one linear order, and validates that a --tickets subset
selection is closed under dependency. A fixed parsing/graph algorithm with
no model judgment, so — like ticket-pickup/scripts/ticket_read.py (T4,
issue #431) — it runs as a plain script rather than a sub-agent dispatch."""

import json
import os
import re
import subprocess  # nosec B404
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

_CHECKLIST_RE = re.compile(r"^- \[[ xX]\][ \t]*#(\d+)[ \t]*(.*)$", re.MULTILINE)
_LABEL_RE = re.compile(r"^([A-Za-z]{1,4}\d+)\b")
_BLOCKED_BY_RE = re.compile(r"(?im)^blocked by:[ \t]*(\S.*)$")
_REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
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


def children_from_sub_issues(sub_issues: list[dict[str, Any]]) -> list[Child]:
    """Children from the epic's native GitHub sub-issues, in the order the
    API lists them (the parent's sub-issue order) — that order is the
    position tie-break. `label` is the title's leading token, e.g. "T1" from
    breakdown.py's "T1 — ..." titles."""
    children: list[Child] = []
    for position, issue in enumerate(sub_issues):
        label_match = _LABEL_RE.match(issue["title"].strip())
        label = label_match.group(1) if label_match else None
        children.append(Child(number=issue["number"], label=label, position=position))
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


@dataclass
class DagResult:
    edges: dict[int, list[int]]  # ticket -> dependency ticket numbers
    wave: dict[int, int]  # ticket -> wave number (default 0)
    position: dict[int, int]  # ticket -> listed order in Sub-issues checklist
    warnings: list[str] = field(default_factory=list[str])


def build_dag(
    epic_body: str,
    child_bodies: dict[int, str],
    children: list[Child] | None = None,
    native_edges: dict[int, list[int]] | None = None,
) -> DagResult:
    """Combine the edge sources per this precedence: a child's native
    GitHub "blocked by" links are authoritative; with none, its own
    Blocked-By line is; with neither, the Waves table is the fallback edge
    source. The Waves table is also the sole wave-number source; a
    disagreement between it and the chosen source is a warning, not a halt.
    An empty native list means "no links", not "confirmed zero deps", so it
    falls through to the text sources. `children` defaults to the epic
    body's checklist (parse_children). Labels are assumed unique; on a
    duplicate, the last-listed child wins for Waves-table label matching."""
    if children is None:
        children = parse_children(epic_body)
    native_edges = native_edges or {}
    label_to_number = {c.label: c.number for c in children if c.label}
    waves = parse_waves_table(epic_body, label_to_number)

    edges: dict[int, list[int]] = {}
    wave: dict[int, int] = {}
    position: dict[int, int] = {}
    warnings: list[str] = []

    for child in children:
        position[child.number] = child.position
        wave[child.number] = waves.get(child.number, (0, []))[0]

        native = native_edges.get(child.number)
        if native:
            declared: list[int] | None = native
            source = "dependency links"
        else:
            declared = parse_blocked_by(child_bodies.get(child.number, ""))
            source = "Blocked By line"
        table_deps = waves.get(child.number)

        if declared is not None:
            resolved = declared
            if table_deps is not None and set(table_deps[1]) != set(declared):
                warnings.append(
                    f"#{child.number}: {source} {sorted(declared)} and "
                    f"Waves-table Depends-on {sorted(table_deps[1])} disagree — "
                    f"using the {source}."
                )
        elif table_deps is not None:
            resolved = table_deps[1]
        else:
            resolved = []
        # Dedupe here (the one place edges are finalized) so a duplicate
        # dependency ref — e.g. "Blocked By: #10, #10" or a "T1, T1" table
        # cell — can't surface as a duplicate validate_closure error line.
        edges[child.number] = list(dict.fromkeys(resolved))

    return DagResult(edges=edges, wave=wave, position=position, warnings=warnings)


class CycleError(Exception):
    def __init__(self, remaining: list[int]):
        self.remaining = sorted(remaining)
        super().__init__(f"dependency cycle detected among tickets: {self.remaining}")


def topo_order(dag: DagResult) -> list[int]:
    """Kahn's algorithm; ties broken by (wave, position) per the ticket's
    stated linearization rule. Edges referencing an issue number outside
    this epic's own children (not one of dag.edges' keys) are ignored —
    this DAG only orders the epic's own nodes."""
    nodes = set(dag.edges)
    in_degree = dict.fromkeys(nodes, 0)
    dependents: dict[int, list[int]] = {n: [] for n in nodes}
    for n, deps in dag.edges.items():
        for d in deps:
            if d not in nodes:
                continue
            in_degree[n] += 1
            dependents[d].append(n)

    ready = [n for n in nodes if in_degree[n] == 0]
    order: list[int] = []
    while ready:
        # O(n^2 log n) frontier re-sort; fine for tens of tickets, switch to
        # heapq with (wave, position, number) keys if this ever orders a
        # large graph
        ready.sort(key=lambda n: (dag.wave.get(n, 0), dag.position.get(n, 0)))
        current = ready.pop(0)
        order.append(current)
        for dependent in dependents[current]:
            in_degree[dependent] -= 1
            if in_degree[dependent] == 0:
                ready.append(dependent)

    if len(order) != len(nodes):
        raise CycleError(remaining=[n for n in nodes if n not in order])
    return order


def validate_closure(
    dag: DagResult, selected: set[int], closed: set[int] | None = None
) -> list[str]:
    """Returns halt-worthy error messages — empty when `selected` is closed
    under dependency. Message wording matches the ticket's spec exactly.
    Dependencies outside the epic (not a key in dag.edges) and dependencies
    in `closed` (already-satisfied blockers) are exempt — only open in-epic
    dependencies gate closure. Checks direct (one-hop)
    dependencies only; after adding a dependency reported as missing,
    re-run validate_closure to surface any further (transitive) gaps."""
    errors: list[str] = []
    for ticket in sorted(selected):
        for dep in dag.edges.get(ticket, []):
            if dep in dag.edges and dep not in selected and dep not in (closed or ()):
                errors.append(
                    f"#{ticket} is blocked by #{dep}, which isn't in --tickets. "
                    f"Add it or drop #{ticket}."
                )
    return errors


_SHELL_TIMEOUT_SECONDS = 60


def _default_run_shell(cmd: list[str]) -> str:
    try:
        result = subprocess.run(  # nosec B603 B607
            cmd,
            capture_output=True,
            text=True,
            timeout=_SHELL_TIMEOUT_SECONDS,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Command {cmd} timed out after {_SHELL_TIMEOUT_SECONDS}s"
        ) from exc
    except OSError as exc:
        raise RuntimeError(f"Command {cmd} could not be run: {exc}") from exc
    if result.returncode != 0:
        raise RuntimeError(
            f"Command {cmd} failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    return result.stdout


def fetch_issue(
    number: int, repo: str, run_shell: Callable[[list[str]], str]
) -> dict[str, Any]:
    output = run_shell(
        ["gh", "issue", "view", str(number), "--repo", repo, "--json", "title,body"]
    )
    return json.loads(output)


def _gh_api_list(path: str, run_shell: Callable[[list[str]], str]) -> list[Any]:
    """GET a paginated list endpoint; --slurp wraps the pages in one outer
    array, flattened here."""
    output = run_shell(["gh", "api", "--paginate", "--slurp", path])
    return [item for page in json.loads(output) for item in page]


def fetch_sub_issues(
    number: int, repo: str, run_shell: Callable[[list[str]], str]
) -> list[dict[str, Any]]:
    return _gh_api_list(f"repos/{repo}/issues/{number}/sub_issues", run_shell)


def fetch_blocked_by(
    number: int, repo: str, run_shell: Callable[[list[str]], str]
) -> list[int]:
    path = f"repos/{repo}/issues/{number}/dependencies/blocked_by"
    return [issue["number"] for issue in _gh_api_list(path, run_shell)]


def fetch_closed(
    numbers: set[int], repo: str, run_shell: Callable[[list[str]], str]
) -> set[int]:
    return {
        n
        for n in sorted(numbers)
        if json.loads(
            run_shell(
                ["gh", "issue", "view", str(n), "--repo", repo, "--json", "state"]
            )
        )["state"]
        == "CLOSED"
    }


def linearize(
    epic: int,
    repo: str,
    tickets: str | None,
    run_shell: Callable[[list[str]], str] = _default_run_shell,
) -> dict[str, Any]:
    """Fetch the epic and its children, build the DAG, validate closure of
    `tickets` (default: every child), topo-sort, and filter the full order
    down to the selected subset while preserving topo order. Closed children
    are left out of the order and reported in `warnings`. `tickets` is
    the raw comma-separated string from the CLI (or None for "all"); it is
    parsed here, inside the try/except, so malformed input fails fast with
    a JSON error instead of crashing before any network call. Never raises —
    every failure path (malformed --tickets, shell error, closure violation,
    unresolvable --tickets entry, cycle) returns
    {"status": "failed", "error": "..."}. A transient gh failure aborts the
    run with status=failed; the caller can simply re-run the command
    (fetches are read-only and idempotent)."""
    try:
        if not _REPO_RE.fullmatch(repo):
            return {
                "status": "failed",
                "error": f"--repo must look like 'owner/repo', got {repo!r}",
            }
        if epic < 0:
            return {
                "status": "failed",
                "error": f"--epic must be non-negative, got {epic}",
            }

        parsed_tickets = (
            [int(t) for t in tickets.split(",") if t.strip()] if tickets else None
        )
        if tickets is not None and not parsed_tickets:
            return {
                "status": "failed",
                "error": "--tickets resolved to no tickets",
            }
        if parsed_tickets is not None and any(t < 0 for t in parsed_tickets):
            return {
                "status": "failed",
                "error": (
                    f"--tickets entries must be non-negative, got {parsed_tickets}"
                ),
            }

        epic_issue = fetch_issue(epic, repo, run_shell)
        epic_body = epic_issue["body"] or ""
        sub_issues = fetch_sub_issues(epic, repo, run_shell)
        children = children_from_sub_issues(sub_issues)
        child_bodies = {s["number"]: s["body"] or "" for s in sub_issues}
        # Checklist children not (yet) linked as native sub-issues — older
        # epics, or a mix of both — are appended after the native ones.
        for child in parse_children(epic_body):
            if child.number in child_bodies:
                continue
            print(f"fetching #{child.number}", file=sys.stderr)
            child_bodies[child.number] = (
                fetch_issue(child.number, repo, run_shell)["body"] or ""
            )
            children.append(
                Child(number=child.number, label=child.label, position=len(children))
            )
        native_edges = {
            c.number: fetch_blocked_by(c.number, repo, run_shell) for c in children
        }
        dag = build_dag(epic_body, child_bodies, children, native_edges)

        selected = set(parsed_tickets) if parsed_tickets is not None else set(dag.edges)
        unresolvable = selected - set(dag.edges)
        if unresolvable:
            return {
                "status": "failed",
                "error": f"--tickets entry not found among epic children: "
                f"{sorted(unresolvable)}",
            }

        # A closed child is already done: it is left out of the order, and as a
        # blocker it is satisfied, so it needn't be in --tickets. A closed
        # selected child is dropped before the closure check, since it won't run
        # and its own open blockers don't matter.
        # ponytail: one `gh issue view` per child; read `state` from the
        # sub_issues payload if epics grow large.
        closed = fetch_closed(set(dag.edges), repo, run_shell)
        dag.warnings.extend(
            f"#{n} is closed — skipped." for n in sorted(selected & closed)
        )
        selected -= closed
        closure_errors = validate_closure(dag, selected, closed)
        if closure_errors:
            return {"status": "failed", "error": "; ".join(closure_errors)}

        full_order = topo_order(dag)
        order = [n for n in full_order if n in selected]
        return {"status": "success", "order": order, "warnings": dag.warnings}
    except CycleError as exc:
        return {"status": "failed", "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 — never-crash backstop, mirrors ticket_read.main
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint. Argparse-level usage errors (e.g. missing --epic) exit
    via SystemExit(2) with argparse's own stderr text and no JSON line —
    this matches ticket_read.py's established precedent."""
    import argparse

    parser = argparse.ArgumentParser(prog="dag")
    parser.add_argument("--epic", required=True, type=int)
    parser.add_argument("--repo", required=True)
    parser.add_argument(
        "--tickets", default=None, help="comma-separated ticket numbers (default: all)"
    )
    args = parser.parse_args(argv)

    result = linearize(args.epic, args.repo, args.tickets, _default_run_shell)
    print(json.dumps(result))
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
