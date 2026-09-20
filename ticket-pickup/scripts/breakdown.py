"""Decision, plan-section-slicing, and sub-issue creation for ticket-pickup's
auto-breakdown feature (tickets #466/#467, T1/T2 of epic #465).

Decides whether a plan gated by adversarial-plan-review's Step 6 change-size
gate should be split into per-task sub-issues ("decompose") or re-run as one
monolithic task via --allow-large ("override"), slices a single
`### Task N: ...` section verbatim out of an already-written implementation
plan, and — on "decompose" — creates one GitHub issue per task, chained via
`Blocked By:`, plus a `## Sub-issues` checklist on the parent ticket.

decide()/extract_task_section() are pure; create_issue(), decompose(), and
append_checklist() are the side-effecting half and DO shell out to `gh`,
so there is no dry-run path through this module: a "decompose" payload
creates real issues. main()'s output is three-shaped — `{"decision":
"override"}` when nothing was created, `{"status": "created" |
"partial-failure", "issues": [...]}` on the decompose path, and
`{"status": "failed", "error": ...}` with NO `issues` key from the
never-crash backstop (malformed stdin, unreadable plan_path — i.e. a crash
before decompose() ran, so there is nothing to report). A consumer that
reads `issues` whenever `decision` is absent will KeyError on that third
shape. T1's `{"decision": "decompose"}` output no longer exists; callers
must key the decompose path off `status`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess  # nosec B404
import sys
import tempfile
from collections.abc import Callable
from typing import Any, Literal, TypedDict


class TaskEstimate(TypedDict):
    task: str
    estimated_loc: int
    files: list[str]


def decide(
    tasks: list[TaskEstimate], threshold: int
) -> Literal["decompose", "override"]:
    """`decompose` only when there are >= 2 tasks and every one of them is
    individually under threshold. A single monolithic task, an empty list, or
    any one task already at/over threshold overrides instead — splitting
    would just recreate the same gate problem inside a child ticket."""
    if len(tasks) < 2:
        return "override"
    if any(t["estimated_loc"] >= threshold for t in tasks):
        return "override"
    return "decompose"


_TASK_HEADING_LINE_RE = re.compile(r"^### Task (\d+):")
_FENCE_LINE_RE = re.compile(r"^(`{3,}|~{3,})(.*)$")


def _task_heading_positions(plan_text: str) -> list[tuple[int, int]]:
    """Return (task_number, char_offset) for each `### Task N:` heading line
    that occurs outside a fenced code block. A plan that quotes another
    plan's headings inside a ``` or ~~~ fence (this file's own Task 1 test
    fixture does exactly that) must not have the fenced text mistaken for a
    real section boundary. Per CommonMark's fence-closing rule, a fence only
    closes on a marker using the SAME character with a run length >= the
    opening marker's, and carrying NO info string -- a shorter marker, a
    differently-typed one (e.g. a ``` block quoted inside a ~~~ fence), or one
    trailed by an info string (```text inside an open ``` fence) is just fence
    content, not a close, and must not be mistaken for one."""
    positions: list[tuple[int, int]] = []
    offset = 0
    fence_char: str | None = None
    fence_len = 0
    for line in plan_text.splitlines(keepends=True):
        m_fence = _FENCE_LINE_RE.match(line.strip())
        if m_fence:
            marker, info = m_fence.group(1), m_fence.group(2)
            if fence_char is None:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and not info:
                fence_char, fence_len = None, 0
        elif fence_char is None:
            m = _TASK_HEADING_LINE_RE.match(line)
            if m:
                positions.append((int(m.group(1)), offset))
        offset += len(line)
    return positions


def extract_task_section(plan_text: str, task_number: int) -> str:
    """Return the `### Task <task_number>: ...` heading and everything up to
    (not including) the next `### Task` heading, or to EOF if it's the last
    one. Raises ValueError if no heading matches `task_number` — a silent
    empty-string return would be indistinguishable from "task has no body" —
    or if more than one heading matches it: an ambiguous plan, where silently
    picking the first match would misattribute the wrong body to a sub-issue."""
    headings = _task_heading_positions(plan_text)
    matches = [i for i, (n, _) in enumerate(headings) if n == task_number]
    if not matches:
        raise ValueError(f"no '### Task {task_number}:' heading found in plan")
    if len(matches) > 1:
        raise ValueError(
            f"{len(matches)} '### Task {task_number}:' headings found "
            "in plan (ambiguous)"
        )
    i = matches[0]
    start = headings[i][1]
    end = headings[i + 1][1] if i + 1 < len(headings) else len(plan_text)
    return plan_text[start:end]


_ISSUE_URL_RE = re.compile(r"/issues/(\d+)\s*$")
_SHELL_TIMEOUT_SECONDS = 60


def _default_run_shell(cmd: list[str]) -> str:
    """Mirrors epic-pickup/scripts/dag.py's _default_run_shell — same timeout,
    same GIT_TERMINAL_PROMPT=0 env, same raise-on-failure contract, so both
    scripts' gh-calling functions are interchangeable with the same
    test-injection pattern. Duplicated rather than imported from dag.py
    because the two live in separate plugin script trees with no cross-plugin
    import convention. One deliberate deviation: gh's output is decoded
    as explicit UTF-8 rather than dag.py's bare text=True, which follows the
    ambient locale and mangles the non-ASCII (em dashes, accents) that every
    plan and ticket body in this repo carries."""
    try:
        result = subprocess.run(  # nosec B603 B607
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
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


def _task_desc(task: TaskEstimate) -> str:
    """'Task 1: First Component' -> 'First Component'."""
    _, _, rest = task["task"].partition(":")
    return rest.strip() or task["task"]


def create_issue(
    *,
    repo: str,
    title: str,
    body: str,
    tmp_dir: str,
    index: int,
    run_shell: Callable[[list[str]], str],
) -> dict[str, Any]:
    """Write body to a file under tmp_dir (created if missing), then
    `gh issue create`. Title is passed directly as a `--title` argv element
    (no file needed -- argv, not a file, is what avoids shell interpolation);
    body goes via --body-file. Raises RuntimeError (propagated from
    run_shell, or raised here when gh's output is unparseable) on failure --
    callers use this to short-circuit on partial failure per the ticket's
    no-silent-orphans requirement. If gh's output doesn't match the expected
    '.../issues/<N>' pattern, the raised error includes the raw output
    verbatim so an operator can reconcile a possibly-already-created issue
    manually.

    The body file is opened with O_NOFOLLOW so a symlink pre-planted at the
    predictable `issue-body-<index>.md` path fails loudly instead of being
    followed and truncated. That guard holds on platforms exposing
    os.O_NOFOLLOW -- every POSIX platform, which is this tool's supported
    environment; anywhere else the flag degrades to 0 and the write behaves
    as a plain open(). O_EXCL is deliberately NOT used: re-running
    decompose() against the same tmp_dir is a legitimate recovery action and
    must still overwrite a plain leftover file."""
    os.makedirs(tmp_dir, exist_ok=True)
    body_path = os.path.join(tmp_dir, f"issue-body-{index}.md")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(body_path, flags, 0o600), "w", encoding="utf-8") as f:
        f.write(body)
    output = run_shell(
        [
            "gh",
            "issue",
            "create",
            "--repo",
            repo,
            "--title",
            title,
            "--body-file",
            body_path,
        ]
    )
    match = _ISSUE_URL_RE.search(output.strip())
    if not match:
        raise RuntimeError(f"could not parse issue number from gh output: {output!r}")
    return {
        "number": int(match.group(1)),
        "url": output.strip().splitlines()[-1].strip(),
    }


def decompose(
    *,
    tasks: list[TaskEstimate],
    plan_text: str,
    repo: str,
    tmp_dir: str,
    run_shell: Callable[[list[str]], str] = _default_run_shell,
) -> dict[str, Any]:
    """Create one GitHub issue per task, in plan order, chained via
    'Blocked By: #<prev>' (matching dag.py's parse_blocked_by() format;
    task 1 gets 'Blocked By: none'). Stops immediately on the first
    failure -- does not create further issues -- and reports exactly which
    issues already exist so nothing is silently orphaned.

    Caller contract: on 'partial-failure', reconcile manually -- there is NO
    supported automatic resume. Re-invoking with the same tasks/plan_text
    restarts at task 1 and creates duplicates with a broken Blocked-By chain,
    and re-invoking with `tasks` sliced down to the unfinished ones is
    refused outright: the pre-pass below requires tasks[i-1] to be `Task i`,
    so a sliced list fails its ordering check and returns 'partial-failure'
    with an empty `issues` -- which reads as "nothing was created" while the
    first run's issues sit on GitHub. Even if it were accepted it would be
    wrong twice: the resumed batch's first task would get 'Blocked By: none',
    severing the chain, and append_checklist would relabel it T1, colliding
    with the real T1. Reconciliation must also look past `issues`: if `gh
    issue create` POSTed successfully and then timed out or was killed, the
    issue exists on GitHub but its URL was never returned, so it appears in
    neither `issues` nor `error` -- check the repo for a `T<n> — ...` titled
    issue too.

    Numbering and plan-slicing are validated for EVERY task up front, before
    the first `gh issue create` runs, so a malformed tasks list (out of order,
    non-contiguous, or naming a task the plan has no section for) creates
    nothing at all. Validating inline would let a leading well-formed task
    create a real issue before a later task tripped the check -- an orphan
    created by input the function was going to reject anyway."""
    sections: list[str] = []
    for i, task in enumerate(tasks, start=1):
        num_match = re.match(r"Task (\d+):", task["task"])
        if not num_match:
            return {
                "status": "partial-failure",
                "issues": [],
                "error": f"could not parse task number from {task['task']!r}",
            }
        task_number = int(num_match.group(1))
        if task_number != i:
            return {
                "status": "partial-failure",
                "issues": [],
                "error": (
                    f"tasks list is not in plan order: expected Task {i}, "
                    f"got {task['task']!r}"
                ),
            }
        try:
            sections.append(extract_task_section(plan_text, task_number))
        except ValueError as exc:
            return {"status": "partial-failure", "issues": [], "error": str(exc)}

    created: list[dict[str, Any]] = []
    prev_number: int | None = None
    for i, (task, section) in enumerate(zip(tasks, sections, strict=True), start=1):
        blocked_by_line = (
            f"Blocked By: #{prev_number}"
            if prev_number is not None
            else "Blocked By: none"
        )
        # Blocked-By goes FIRST, ahead of the plan prose, because dag.py's
        # parse_blocked_by() uses _BLOCKED_BY_RE.search() and therefore takes
        # the LEFTMOST "Blocked by:" line in the body. Putting the generated
        # line first makes it the one dag.py finds even when the plan's own
        # prose carries a "Blocked by:" line of its own. Do not reorder.
        body = f"{blocked_by_line}\n\n{section.rstrip()}\n"
        title = f"T{i} — {_task_desc(task)}"
        print(f"creating issue for task {i}/{len(tasks)}: {title}", file=sys.stderr)
        try:
            issue = create_issue(
                repo=repo,
                title=title,
                body=body,
                tmp_dir=tmp_dir,
                index=i,
                run_shell=run_shell,
            )
        except Exception as exc:  # noqa: BLE001 — any post-creation failure must
            # still report issues already created on GitHub; an enumerated
            # exception list is exactly what leaked create_issue's OSError
            # (os.makedirs/open) before.
            return {"status": "partial-failure", "issues": created, "error": str(exc)}
        created.append(issue)
        prev_number = issue["number"]
    return {"status": "created", "issues": created}


def build_checklist_line(issue: dict[str, Any], task: TaskEstimate, index: int) -> str:
    """'- [ ] #42 T1 First Component' -- matches dag.py's parse_children()
    regex (^- \\[[ xX]\\][ \\t]*#(\\d+)[ \\t]*(.*)$) and its label convention
    (leading [A-Za-z]{1,4}\\d+ token, e.g. 'T1')."""
    return f"- [ ] #{issue['number']} T{index} {_task_desc(task)}"


def append_checklist(
    *,
    ticket_number: int,
    repo: str,
    issues: list[dict[str, Any]],
    tasks: list[TaskEstimate],
    run_shell: Callable[[list[str]], str] = _default_run_shell,
) -> None:
    """Fetch the ticket's current body and append a checklist section
    (one build_checklist_line() per created issue, in plan order), then
    gh issue edit. Only call after every issue in `issues` was created
    successfully -- never partial.

    Read-modify-write: this reads the current body, appends in memory, and
    writes the whole body back unconditionally -- a human or concurrent
    automation editing the ticket between the two calls has its edit
    silently discarded. Accepted risk: decompose runs once per ticket,
    single-operator; revisit with an updatedAt precondition check if
    concurrent edits become a real occurrence.

    The append is unconditional, so calling this twice against one ticket
    leaves two `## Sub-issues` sections and dag.py's parse_children() —
    which scans checklist lines regardless of heading — then sees both sets.
    Deliberately not de-duplicated by stripping the previous section: after
    the manual reconciliation decompose()'s contract requires, the previous
    section is the only record of the earlier run's issues, and this call
    knows nothing about them, so stripping it would erase them from the
    ticket. A second section is a recoverable failure that leaves every
    issue number visible; a silently truncated one is not."""
    output = run_shell(
        ["gh", "issue", "view", str(ticket_number), "--repo", repo, "--json", "body"]
    )
    body = json.loads(output)["body"] or ""
    lines = [
        build_checklist_line(issue, task, i)
        for i, (issue, task) in enumerate(zip(issues, tasks, strict=True), start=1)
    ]
    new_body = body.rstrip("\n") + "\n\n## Sub-issues\n" + "\n".join(lines) + "\n"
    with tempfile.TemporaryDirectory() as tmp_dir:
        body_path = os.path.join(tmp_dir, "checklist-body.md")
        with open(body_path, "w", encoding="utf-8") as f:
            f.write(new_body)
        run_shell(
            [
                "gh",
                "issue",
                "edit",
                str(ticket_number),
                "--repo",
                repo,
                "--body-file",
                body_path,
            ]
        )


def main(argv: list[str] | None = None) -> int:
    """Read `{tasks, threshold}` JSON from stdin (plus `plan_path`, `repo`,
    `tmp_dir`, `ticket_number` when tasks are expected to decompose) and
    print the result. `threshold` has no local default: gate.py's
    `evaluate_gate` is the single source of truth for the 300-LOC default,
    so callers pass the same threshold value they got from that gate run
    rather than this file restating it as a second, driftable constant.

    `decision == "override"` prints `{"decision":
    "override"}` exactly as T1 did -- no gh calls, no need for the
    decompose-only payload keys. `decision == "decompose"` calls decompose()
    and, only once every issue was created successfully, append_checklist();
    a failure in EITHER step returns the issues already created rather than
    falling through to the generic never-crash backstop below -- an
    append_checklist() failure after a fully successful decompose() must not
    make the created issues disappear from the caller's view."""
    try:
        payload: dict[str, Any] = json.load(sys.stdin)
        tasks = payload["tasks"]
        threshold = payload["threshold"]
        decision = decide(tasks, threshold)

        if decision == "override":
            print(json.dumps({"decision": decision}))
            return 0

        with open(payload["plan_path"], encoding="utf-8") as f:
            plan_text = f.read()
        result = decompose(
            tasks=tasks,
            plan_text=plan_text,
            repo=payload["repo"],
            tmp_dir=payload["tmp_dir"],
            run_shell=_default_run_shell,
        )
        if result["status"] == "created":
            try:
                append_checklist(
                    ticket_number=payload["ticket_number"],
                    repo=payload["repo"],
                    issues=result["issues"],
                    tasks=tasks,
                    run_shell=_default_run_shell,
                )
            except Exception as exc:  # noqa: BLE001 — any post-decompose failure
                # (e.g. json.JSONDecodeError/KeyError on malformed `gh issue
                # view` output) must still surface the issues already
                # created on GitHub rather than falling through to the
                # generic backstop below, which has no `issues` key.
                result = {
                    "status": "partial-failure",
                    "issues": result["issues"],
                    "error": f"checklist append failed: {exc}",
                }
        print(json.dumps(result))
        return 0 if result["status"] == "created" else 1
    except Exception as exc:  # noqa: BLE001 — never-crash backstop, mirrors loop_tier.main
        import traceback

        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}))
        print(traceback.format_exc(), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
