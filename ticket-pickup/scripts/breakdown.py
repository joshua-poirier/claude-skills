"""Decision, plan-section-slicing, and sub-issue creation for ticket-pickup's
auto-breakdown feature (tickets #466/#467, T1/T2 of epic #465).
Zero-LOC (verification-only) tasks never become their own issue: they fold
into a neighbouring code task's issue (fold_zero_loc()).

Decides whether a plan gated by adversarial-plan-review's Step 6 change-size
gate should be split into per-task sub-issues ("decompose") or re-run as one
monolithic task via --allow-large ("override"), slices a single
`### Task N: ...` section verbatim out of an already-written implementation
plan, and — on "decompose" — creates one GitHub issue per task group, each linked
to the parent ticket as a native sub-issue and chained to the previous task
via a native "blocked by" dependency (what epic-pickup's dag.py reads).

decide()/extract_task_section() are pure; create_issue(), link_issue(), and
decompose() shell out to `gh` and create real issues. main() takes either a
stdin JSON payload or `--gate-file <gate.json>` (gate.py's output, validated
by load_gate(); `--plan-path/--repo/--ticket/--tmp-dir` replace the payload's
plan_path/repo/ticket_number/tmp_dir). `--gate-file X --decide` is the
side-effect-free path: it prints `{"decision", "threshold",
"estimated_loc_total", "per_task_loc"}` and makes no `gh` calls.

main()'s output is three-shaped -- `{"decision": "override"}` when nothing was
created, `{"status": "created" | "partial-failure", "issues": [...]}` on the
decompose path, and `{"status": "failed", "error": ...}` with NO `issues` key
from the never-crash backstop (bad flags, invalid gate file, malformed stdin,
unreadable plan -- a failure before decompose() ran). A consumer that reads
`issues` whenever `decision` is absent will KeyError on that third shape.
The decompose path never prints
`{"decision": "decompose"}` (only --decide does); key it off `status`.

Before creating anything, check_not_decomposed() fails the run
(`already-decomposed` / `guard-unverifiable: ...`, exit 1) if the parent
ticket already has sub-issues. The guard is best-effort and does not protect
against two concurrent runs. After a partial decompose a re-run fails
`already-decomposed` if any sub-issue was linked, so close the created issues
(or finish linking by hand) before retrying.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # nosec B404
import sys
from collections.abc import Callable
from typing import Any, Literal, TypedDict, TypeGuard


class TaskEstimate(TypedDict):
    task: str
    estimated_loc: int
    files: list[str]


def fold_zero_loc(tasks: list[TaskEstimate]) -> list[list[int]]:
    """0-based task indices per issue, in plan order. A zero-LOC task changes
    no repo lines, so it joins the previous group, or the next code task's
    group when it leads the plan; an all-zero plan is one group."""
    groups: list[list[int]] = []
    pending: list[int] = []
    for i, t in enumerate(tasks):
        if t["estimated_loc"] == 0 and groups:
            groups[-1].append(i)
        elif t["estimated_loc"] == 0:
            pending.append(i)
        else:
            groups.append([*pending, i])
            pending = []
    return groups or ([pending] if pending else [])


def decide(
    tasks: list[TaskEstimate], threshold: int
) -> Literal["decompose", "override"]:
    """`decompose` only when there are >= 2 issues after folding zero-LOC
    tasks into a neighbour and every task is individually under threshold. A
    single monolithic task, an empty list, or any one task already at/over
    threshold overrides instead — splitting would just recreate the same gate
    problem inside a child ticket."""
    if len(fold_zero_loc(tasks)) < 2:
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


def link_issue(
    *,
    repo: str,
    parent: int,
    number: int,
    blocked_by_id: int | None,
    run_shell: Callable[[list[str]], str],
) -> int:
    """Attach #number to #parent as a native sub-issue and, when
    blocked_by_id is given, mark it blocked by that issue. Both endpoints take
    the issue's database id, not its #number, so this looks it up first and
    returns it for the next link in the chain."""
    issue_id = int(
        run_shell(["gh", "api", f"repos/{repo}/issues/{number}", "--jq", ".id"])
    )
    run_shell(
        [
            "gh",
            "api",
            "-X",
            "POST",
            f"repos/{repo}/issues/{parent}/sub_issues",
            "-F",
            f"sub_issue_id={issue_id}",
        ]
    )
    if blocked_by_id is not None:
        run_shell(
            [
                "gh",
                "api",
                "-X",
                "POST",
                f"repos/{repo}/issues/{number}/dependencies/blocked_by",
                "-F",
                f"issue_id={blocked_by_id}",
            ]
        )
    return issue_id


def check_not_decomposed(
    *, repo: str, ticket: int, run_shell: Callable[[list[str]], str]
) -> str | None:
    """None when #ticket has no sub-issues yet; otherwise the error string."""
    try:
        count = int(
            run_shell(
                [
                    "gh",
                    "api",
                    f"repos/{repo}/issues/{ticket}/sub_issues?per_page=1",
                    "--jq",
                    "length",
                ]
            ).strip()
        )
    except Exception as exc:  # noqa: BLE001
        return f"guard-unverifiable: {exc}"
    return "already-decomposed" if count > 0 else None


def decompose(
    *,
    tasks: list[TaskEstimate],
    plan_text: str,
    repo: str,
    parent: int,
    tmp_dir: str,
    run_shell: Callable[[list[str]], str] = _default_run_shell,
) -> dict[str, Any]:
    """Create one GitHub issue per task (zero-LOC tasks fold into a
    neighbouring task's issue), in plan order, each linked to
    #parent as a native sub-issue and blocked by the previous task's issue
    (task 1 has no blocker). Stops immediately on the first failure --
    does not create further issues -- and reports exactly which issues
    already exist so nothing is silently orphaned. An issue whose create
    succeeded but whose linking failed is still reported in `issues`.

    Caller contract: on 'partial-failure', reconcile manually -- there is NO
    supported automatic resume. Re-invoking with the same tasks/plan_text
    restarts at task 1 and creates duplicates with a broken dependency chain,
    and re-invoking with `tasks` sliced down to the unfinished ones is
    refused outright: the pre-pass below requires tasks[i-1] to be `Task i`,
    so a sliced list fails its ordering check and returns 'partial-failure'
    with an empty `issues` -- which reads as "nothing was created" while the
    first run's issues sit on GitHub. Even if it were accepted it would be
    wrong twice: the resumed batch's first task would get no blocker,
    severing the chain, and would be titled T1, colliding with the real T1.
    Reconciliation must also look past `issues`: if `gh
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
        num_match = re.match(r"Task (\d+):", _HEADING_PREFIX_RE.sub("", task["task"]))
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

    groups = fold_zero_loc(tasks)
    folded = [
        f"Task {j + 1} -> T{g}"
        for g, idxs in enumerate(groups, start=1)
        for j in idxs
        if tasks[j]["estimated_loc"] == 0
    ]
    if folded:
        print(
            f"{len(tasks)} plan tasks folded to {len(groups)} issues: "
            + ", ".join(folded),
            file=sys.stderr,
        )

    created: list[dict[str, Any]] = []
    prev_id: int | None = None
    for i, idxs in enumerate(groups, start=1):
        anchor = next((j for j in idxs if tasks[j]["estimated_loc"] > 0), idxs[0])
        body = "\n\n".join(sections[j].rstrip() for j in idxs) + "\n"
        # The "T<i> — " title prefix is the label dag.py resolves Waves-table
        # references against.
        title = f"T{i} — {_task_desc(tasks[anchor])}"
        print(f"creating issue for task {i}/{len(groups)}: {title}", file=sys.stderr)
        try:
            issue = create_issue(
                repo=repo,
                title=title,
                body=body,
                tmp_dir=tmp_dir,
                index=i,
                run_shell=run_shell,
            )
            created.append(issue)
            prev_id = link_issue(
                repo=repo,
                parent=parent,
                number=issue["number"],
                blocked_by_id=prev_id,
                run_shell=run_shell,
            )
        except Exception as exc:  # noqa: BLE001 — any post-creation failure must
            # still report issues already created on GitHub; an enumerated
            # exception list is exactly what leaked create_issue's OSError
            # (os.makedirs/open) before.
            return {"status": "partial-failure", "issues": created, "error": str(exc)}
    return {"status": "created", "issues": created}


_TASK_NUM_RE = re.compile(r"^Task (\d+):")
_HEADING_PREFIX_RE = re.compile(r"^#+\s*")


def _is_int(v: Any) -> TypeGuard[int]:
    return isinstance(v, int) and not isinstance(v, bool)


def load_gate(path: str) -> tuple[list[TaskEstimate], int, int]:
    """Read and validate a gate.py output file; returns (tasks sorted by task
    number, threshold, estimated_loc_total). Raises ValueError if invalid."""
    try:
        with open(path, encoding="utf-8") as f:
            gate = json.load(f)
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read gate file {path!r}: {exc}") from exc
    if not isinstance(gate, dict):
        raise ValueError("gate file must be a JSON object")
    threshold = gate.get("threshold")
    total = gate.get("estimated_loc_total")
    if not _is_int(threshold):
        raise ValueError("gate 'threshold' must be an int")
    if not _is_int(total) or total < 0:
        raise ValueError("gate 'estimated_loc_total' must be a non-negative int")
    raw = gate.get("tasks")
    if not isinstance(raw, list) or not raw:
        raise ValueError("gate 'tasks' must be a non-empty list")
    numbered: list[tuple[int, TaskEstimate]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError(f"gate task entry is not an object: {entry!r}")
        name = entry.get("task")
        if isinstance(name, str):
            name = _HEADING_PREFIX_RE.sub("", name)
        m = _TASK_NUM_RE.match(name) if isinstance(name, str) else None
        if not m or not isinstance(name, str):
            raise ValueError(f"gate task name must start 'Task N:': {name!r}")
        loc = entry.get("estimated_loc")
        if not _is_int(loc) or loc < 0:
            raise ValueError(f"{name!r}: 'estimated_loc' must be a non-negative int")
        files = entry.get("files")
        if not isinstance(files, list) or not all(isinstance(x, str) for x in files):
            raise ValueError(f"{name!r}: 'files' must be a list of str")
        numbered.append(
            (
                int(m.group(1)),
                {"task": name, "estimated_loc": loc, "files": files},
            )
        )
    numbered.sort(key=lambda pair: pair[0])
    if [n for n, _ in numbered] != list(range(1, len(numbered) + 1)):
        raise ValueError("gate task numbers must be exactly 1..N")
    tasks = [t for _, t in numbered]
    if sum(t["estimated_loc"] for t in tasks) != total:
        raise ValueError("gate task LOC does not sum to 'estimated_loc_total'")
    return tasks, threshold, total


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="breakdown.py")
    parser.add_argument("--gate-file")
    parser.add_argument("--decide", action="store_true")
    parser.add_argument("--plan-path")
    parser.add_argument("--repo")
    parser.add_argument("--ticket", type=int)
    parser.add_argument("--tmp-dir")
    return parser.parse_args(argv)


def _gate_payload(
    args: argparse.Namespace, tasks: list[TaskEstimate], threshold: int
) -> dict[str, Any]:
    flags = {
        "--plan-path": args.plan_path,
        "--repo": args.repo,
        "--ticket": args.ticket,
        "--tmp-dir": args.tmp_dir,
    }
    missing = [f for f, v in flags.items() if v is None]
    if missing:
        raise ValueError(f"--gate-file requires {', '.join(missing)}")
    return {
        "tasks": tasks,
        "threshold": threshold,
        "plan_path": args.plan_path,
        "repo": args.repo,
        "ticket_number": args.ticket,
        "tmp_dir": args.tmp_dir,
    }


def main(argv: list[str] | None = None) -> int:
    """Read `{tasks, threshold}` JSON from stdin (plus `plan_path`, `repo`,
    `tmp_dir`, `ticket_number` when tasks are expected to decompose), or take
    a validated `--gate-file`, and print the result. `threshold` has no local
    default: gate.py's
    `evaluate_gate` is the single source of truth for the 300-LOC default,
    so callers pass the same threshold value they got from that gate run
    rather than this file restating it as a second, driftable constant.

    `decision == "override"` prints `{"decision":
    "override"}` exactly as T1 did -- no gh calls, no need for the
    decompose-only payload keys. `decision == "decompose"` calls decompose(),
    which reports the issues already created on any failure rather than
    falling through to the generic never-crash backstop below."""
    try:
        try:
            args = _parse_args(argv)
        except SystemExit as exc:
            if exc.code == 0:
                return 0
            raise ValueError("invalid command-line arguments") from exc
        if args.decide and args.gate_file is None:
            raise ValueError("--decide requires --gate-file")
        if args.gate_file is not None:
            tasks, threshold, total = load_gate(args.gate_file)
            if args.decide:
                print(
                    json.dumps(
                        {
                            "decision": decide(tasks, threshold),
                            "threshold": threshold,
                            "estimated_loc_total": total,
                            "per_task_loc": [t["estimated_loc"] for t in tasks],
                        }
                    )
                )
                return 0
            payload = _gate_payload(args, tasks, threshold)
        else:
            payload = json.load(sys.stdin)
        tasks = payload["tasks"]
        threshold = payload["threshold"]
        decision = decide(tasks, threshold)

        if decision == "override":
            print(json.dumps({"decision": decision}))
            return 0

        guard_error = check_not_decomposed(
            repo=payload["repo"],
            ticket=payload["ticket_number"],
            run_shell=_default_run_shell,
        )
        if guard_error is not None:
            print(json.dumps({"status": "failed", "error": guard_error}))
            return 1

        with open(payload["plan_path"], encoding="utf-8") as f:
            plan_text = f.read()
        result = decompose(
            tasks=tasks,
            plan_text=plan_text,
            repo=payload["repo"],
            parent=payload["ticket_number"],
            tmp_dir=payload["tmp_dir"],
            run_shell=_default_run_shell,
        )
        print(json.dumps(result))
        return 0 if result["status"] == "created" else 1
    except Exception as exc:  # noqa: BLE001 — never-crash backstop, mirrors loop_tier.main
        import traceback

        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}))
        print(traceback.format_exc(), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
