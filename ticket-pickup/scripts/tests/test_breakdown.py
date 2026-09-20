import io
import json
import pathlib
import subprocess
import sys as _sys

import breakdown
import pytest
from breakdown import (
    append_checklist,
    build_checklist_line,
    create_issue,
    decide,
    decompose,
    extract_task_section,
)


def test_two_tasks_both_under_threshold_decomposes() -> None:
    tasks = [
        {"task": "Task 1: Foo", "estimated_loc": 100, "files": ["a.py"]},
        {"task": "Task 2: Bar", "estimated_loc": 150, "files": ["b.py"]},
    ]
    assert decide(tasks, threshold=300) == "decompose"


def test_single_task_overrides_even_if_under_threshold() -> None:
    tasks = [{"task": "Task 1: Foo", "estimated_loc": 50, "files": ["a.py"]}]
    assert decide(tasks, threshold=300) == "override"


def test_one_task_over_threshold_overrides_whole_set() -> None:
    tasks = [
        {"task": "Task 1: Foo", "estimated_loc": 100, "files": ["a.py"]},
        {"task": "Task 2: Bar", "estimated_loc": 300, "files": ["b.py"]},
    ]
    assert decide(tasks, threshold=300) == "override"


def test_all_tasks_exactly_at_threshold_overrides() -> None:
    """>= threshold counts as over, mirroring gate.py's own >= convention."""
    tasks = [
        {"task": "Task 1: Foo", "estimated_loc": 300, "files": ["a.py"]},
        {"task": "Task 2: Bar", "estimated_loc": 300, "files": ["b.py"]},
    ]
    assert decide(tasks, threshold=300) == "override"


def test_empty_task_list_overrides() -> None:
    assert decide([], threshold=300) == "override"


_PLAN = """# Some Plan

**Goal:** stuff

### Task 1: First Component

**Files:**
- Create: `a.py`

Step 1 body.

### Task 2: Second Component

**Files:**
- Create: `b.py`

Step 1 body.
Step 2 body.

### Task 3: Third Component

Last section, runs to EOF.
No trailing heading after this.
"""


def test_extract_middle_task_section_stops_at_next_heading() -> None:
    section = extract_task_section(_PLAN, 2)
    assert section.startswith("### Task 2: Second Component")
    assert "### Task 3" not in section
    assert "Step 2 body." in section


def test_extract_first_task_section() -> None:
    section = extract_task_section(_PLAN, 1)
    assert section.startswith("### Task 1: First Component")
    assert "### Task 2" not in section


def test_extract_last_task_section_runs_to_eof() -> None:
    section = extract_task_section(_PLAN, 3)
    assert section.startswith("### Task 3: Third Component")
    assert section.rstrip().endswith("No trailing heading after this.")


def test_extract_missing_task_number_raises() -> None:
    with pytest.raises(ValueError, match="Task 99"):
        extract_task_section(_PLAN, 99)


_PLAN_FENCE_AWARE = """### Task 1: Real Heading

Body text.

~~~text
### Task 2: Fake Heading Inside A Fence
This line only looks like a heading — it's fenced example text, not real.
~~~

Body continues after the fence closes.

### Task 2: Real Second Task

Real body.
"""


def test_extract_task_section_ignores_heading_inside_fenced_block() -> None:
    """A `### Task N:`-shaped line inside a ``` or ~~~ fence (e.g. a plan
    quoting another plan's headings, as this very fixture does) must not be
    treated as a real section boundary."""
    section = extract_task_section(_PLAN_FENCE_AWARE, 1)
    assert section.startswith("### Task 1: Real Heading")
    assert "Fake Heading Inside A Fence" in section
    assert "Real body." not in section


_PLAN_NESTED_MISMATCHED_FENCE = (
    "### Task 1: Real Heading\n"
    "\n"
    "Body text.\n"
    "\n"
    "~~~text\n"
    "```\n"
    "### Task 2: Fake Heading Inside A Nested Fence\n"
    "This line is still inside the outer ~~~ fence even though an inner\n"
    "``` marker appears -- a ``` cannot close a ~~~ fence.\n"
    "```\n"
    "~~~\n"
    "\n"
    "Body continues after the outer fence closes.\n"
    "\n"
    "### Task 2: Real Second Task\n"
    "\n"
    "Real body.\n"
)


def test_extract_task_section_ignores_heading_inside_nested_mismatched_fence() -> None:
    """A ``` marker nested inside an open ~~~ fence must not close it --
    CommonMark only closes a fence on a marker of the SAME character (and at
    least as long). A '### Task N:' line still inside the still-open outer
    fence must not be mistaken for a real heading."""
    section = extract_task_section(_PLAN_NESTED_MISMATCHED_FENCE, 1)
    assert section.startswith("### Task 1: Real Heading")
    assert "Fake Heading Inside A Nested Fence" in section
    assert "Real body." not in section


_PLAN_INFO_STRING_FENCE = (
    "### Task 1: Real Heading\n"
    "\n"
    "Example of a plan quoting a fenced example:\n"
    "\n"
    "```markdown\n"
    "````text\n"
    "### Task 7: Fake Heading Behind An Info String\n"
    "````\n"
    "\n"
    "More real body for task 1.\n"
    "\n"
    "### Task 2: Real Second Task\n"
    "\n"
    "Real body.\n"
)


def test_extract_task_section_info_string_line_does_not_close_fence() -> None:
    """CommonMark 4.5: a closing fence may not carry an info string, so
    '```text' inside an open ``` fence is fence content, not a close. Treating
    it as a close would silently truncate Task 1's section mid-fence and
    surface the fenced '### Task 7' line as a real heading."""
    section = extract_task_section(_PLAN_INFO_STRING_FENCE, 1)
    assert section.startswith("### Task 1: Real Heading")
    assert "Fake Heading Behind An Info String" in section
    assert "More real body for task 1." in section
    assert "Real body." not in section


_PLAN_DUPLICATE_HEADING = """### Task 1: First

Body A.

### Task 1: First Again

Body B.
"""


def test_extract_task_section_duplicate_heading_raises() -> None:
    with pytest.raises(ValueError, match="ambiguous"):
        extract_task_section(_PLAN_DUPLICATE_HEADING, 1)


def test_cli_decide_prints_decision(tmp_path: pathlib.Path) -> None:
    """Exercises main() as a real subprocess. Deliberately uses a payload
    that decides "override" -- a "decompose" decision now requires
    plan_path/repo/tmp_dir/ticket_number and shells out to gh via
    _default_run_shell, which a subprocess-boundary CLI test can't safely
    fake (it would need live `gh` and would create real GitHub issues).
    The decompose/checklist path is covered by the in-process
    test_main_decompose_payload_creates_issues_and_appends_checklist
    below, which monkeypatches breakdown._default_run_shell."""
    payload = json.dumps(
        {
            "tasks": [
                {"task": "Task 1: Foo", "estimated_loc": 300, "files": []},
                {"task": "Task 2: Bar", "estimated_loc": 150, "files": []},
            ],
            "threshold": 300,
        }
    )
    script = pathlib.Path(__file__).parent.parent / "breakdown.py"
    result = subprocess.run(
        [_sys.executable, str(script)],
        input=payload,
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )
    assert result.returncode == 0
    assert json.loads(result.stdout) == {"decision": "override"}


def _fake_run_shell(responses):
    """Returns a run_shell callable that pops one canned response per call,
    in order. Each response is either a string (stdout) or an Exception
    instance to raise."""
    calls = []

    def run_shell(cmd):
        calls.append(cmd)
        response = responses[len(calls) - 1]
        if isinstance(response, Exception):
            raise response
        return response

    run_shell.calls = calls
    return run_shell


def test_create_issue_parses_number_and_url_from_gh_output(tmp_path):
    """The body is asserted as raw BYTES, not via read_text(): every plan in
    this repo carries em dashes, and the body file must be UTF-8 regardless
    of the ambient locale. read_text() would decode with the same wrong
    locale the write used and mask the mismatch."""
    run_shell = _fake_run_shell(["https://github.com/acme/repo/issues/42\n"])
    issue = create_issue(
        repo="acme/repo",
        title="T1 — Some Task",
        body="body text — café",
        tmp_dir=str(tmp_path),
        index=1,
        run_shell=run_shell,
    )
    assert issue == {"number": 42, "url": "https://github.com/acme/repo/issues/42"}
    assert (tmp_path / "issue-body-1.md").read_bytes() == "body text — café".encode()
    cmd = run_shell.calls[0]
    assert cmd[:3] == ["gh", "issue", "create"]
    assert "--body-file" in cmd
    assert str(tmp_path / "issue-body-1.md") in cmd


def test_create_issue_raises_on_gh_failure(tmp_path):
    run_shell = _fake_run_shell([RuntimeError("gh: network error")])
    with pytest.raises(RuntimeError, match="network error"):
        create_issue(
            repo="acme/repo",
            title="T1 — Some Task",
            body="body",
            tmp_dir=str(tmp_path),
            index=1,
            run_shell=run_shell,
        )


def test_create_issue_refuses_to_write_through_a_symlink(tmp_path):
    """A symlink pre-planted at the predictable body-file path must not be
    followed -- O_NOFOLLOW turns it into an OSError instead of truncating
    whatever the link points at."""
    target = tmp_path / "victim.txt"
    target.write_text("do not clobber me")
    (tmp_path / "issue-body-1.md").symlink_to(target)
    run_shell = _fake_run_shell([])

    with pytest.raises(OSError):
        create_issue(
            repo="acme/repo",
            title="T1 — Some Task",
            body="body",
            tmp_dir=str(tmp_path),
            index=1,
            run_shell=run_shell,
        )
    assert target.read_text() == "do not clobber me"
    assert run_shell.calls == []


def test_create_issue_overwrites_a_plain_leftover_file(tmp_path):
    """O_EXCL is deliberately not used: re-running against the same tmp_dir is
    a legitimate recovery action and must still overwrite a stale body file."""
    (tmp_path / "issue-body-1.md").write_text("stale body from a prior run")
    run_shell = _fake_run_shell(["https://github.com/acme/repo/issues/42\n"])

    issue = create_issue(
        repo="acme/repo",
        title="T1 — Some Task",
        body="fresh body",
        tmp_dir=str(tmp_path),
        index=1,
        run_shell=run_shell,
    )
    assert issue["number"] == 42
    assert (tmp_path / "issue-body-1.md").read_text() == "fresh body"


_DECOMPOSE_PLAN = """# Some Plan

### Task 1: First Component

Body of task 1.

### Task 2: Second Component

Body of task 2.
"""

_DECOMPOSE_TASKS = [
    {"task": "Task 1: First Component", "estimated_loc": 100, "files": ["a.py"]},
    {"task": "Task 2: Second Component", "estimated_loc": 120, "files": ["b.py"]},
]


def test_decompose_creates_issues_chained_in_plan_order(tmp_path):
    run_shell = _fake_run_shell(
        [
            "https://github.com/acme/repo/issues/10\n",
            "https://github.com/acme/repo/issues/11\n",
        ]
    )
    result = decompose(
        tasks=_DECOMPOSE_TASKS,
        plan_text=_DECOMPOSE_PLAN,
        repo="acme/repo",
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    assert result == {
        "status": "created",
        "issues": [
            {"number": 10, "url": "https://github.com/acme/repo/issues/10"},
            {"number": 11, "url": "https://github.com/acme/repo/issues/11"},
        ],
    }
    first_body = (tmp_path / "issue-body-1.md").read_text()
    second_body = (tmp_path / "issue-body-2.md").read_text()
    assert "Blocked By: none" in first_body
    assert "Body of task 1." in first_body
    assert "Blocked By: #10" in second_body
    assert "Body of task 2." in second_body


def test_decompose_reports_created_issues_when_file_write_raises_oserror(tmp_path):
    """create_issue's os.makedirs/open calls can raise OSError, not just
    RuntimeError. A pre-existing directory at the second body-file path makes
    the second issue's `open(..., "w")` raise IsADirectoryError (an OSError
    subclass) without any monkeypatching. decompose() must still report the
    issue already created for task 1 rather than losing it to a too-narrow
    except clause."""
    (tmp_path / "issue-body-2.md").mkdir()
    run_shell = _fake_run_shell(["https://github.com/acme/repo/issues/10\n"])
    result = decompose(
        tasks=_DECOMPOSE_TASKS,
        plan_text=_DECOMPOSE_PLAN,
        repo="acme/repo",
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    assert result["status"] == "partial-failure"
    assert result["issues"] == [
        {"number": 10, "url": "https://github.com/acme/repo/issues/10"}
    ]
    assert "error" in result


def test_decompose_stops_on_first_gh_failure_and_reports_created_so_far(tmp_path):
    run_shell = _fake_run_shell(
        [
            "https://github.com/acme/repo/issues/10\n",
            RuntimeError("gh: rate limited"),
        ]
    )
    result = decompose(
        tasks=_DECOMPOSE_TASKS,
        plan_text=_DECOMPOSE_PLAN,
        repo="acme/repo",
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    assert result["status"] == "partial-failure"
    assert result["issues"] == [
        {"number": 10, "url": "https://github.com/acme/repo/issues/10"}
    ]
    assert "rate limited" in result["error"]
    assert len(run_shell.calls) == 2


def test_build_checklist_line_matches_dag_py_convention():
    issue = {"number": 42, "url": "https://github.com/acme/repo/issues/42"}
    task = {"task": "Task 1: First Component", "estimated_loc": 100, "files": []}
    line = build_checklist_line(issue, task, 1)
    assert line == "- [ ] #42 T1 First Component"


def test_append_checklist_preserves_existing_body_and_appends_section(tmp_path):
    """The body file lives in a TemporaryDirectory that's cleaned up before
    append_checklist() returns, so the fake run_shell must capture the file's
    contents at call time rather than the test reading it back afterward."""
    captured: dict[str, str] = {}

    def run_shell(cmd):
        if cmd[:3] == ["gh", "issue", "view"]:
            return '{"body": "Existing ticket body.\\n"}'
        assert cmd[:3] == ["gh", "issue", "edit"]
        body_file = cmd[cmd.index("--body-file") + 1]
        captured["body"] = pathlib.Path(body_file).read_text()
        return ""

    issues = [
        {"number": 10, "url": "https://github.com/acme/repo/issues/10"},
        {"number": 11, "url": "https://github.com/acme/repo/issues/11"},
    ]
    append_checklist(
        ticket_number=466,
        repo="acme/repo",
        issues=issues,
        tasks=_DECOMPOSE_TASKS,
        run_shell=run_shell,
    )
    new_body = captured["body"]
    assert "Existing ticket body." in new_body
    assert "- [ ] #10 T1 First Component" in new_body
    assert "- [ ] #11 T2 Second Component" in new_body


def test_create_issue_includes_raw_output_when_number_unparseable(tmp_path):
    run_shell = _fake_run_shell(["Warning: something unrelated\n"])
    with pytest.raises(RuntimeError, match="Warning: something unrelated"):
        create_issue(
            repo="acme/repo",
            title="T1 — Some Task",
            body="body",
            tmp_dir=str(tmp_path),
            index=1,
            run_shell=run_shell,
        )


def test_decompose_rejects_non_contiguous_task_order_without_creating_anything(
    tmp_path,
):
    run_shell = _fake_run_shell([])
    reordered_tasks = [_DECOMPOSE_TASKS[1], _DECOMPOSE_TASKS[0]]
    result = decompose(
        tasks=reordered_tasks,
        plan_text=_DECOMPOSE_PLAN,
        repo="acme/repo",
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    assert result["status"] == "partial-failure"
    assert result["issues"] == []
    assert run_shell.calls == []


def test_decompose_validates_every_task_before_creating_any_issue(tmp_path):
    """A leading well-formed task must not get a real issue created before a
    later task trips the ordering check -- validation is a full pre-pass, so
    a gap at Task 3 creates nothing at all, not one orphan for Task 1."""
    plan = (
        "# Some Plan\n\n### Task 1: First Component\n\nBody of task 1.\n\n"
        "### Task 3: Third Component\n\nBody of task 3.\n"
    )
    gapped_tasks = [
        {"task": "Task 1: First Component", "estimated_loc": 100, "files": []},
        {"task": "Task 3: Third Component", "estimated_loc": 120, "files": []},
    ]
    run_shell = _fake_run_shell([])

    result = decompose(
        tasks=gapped_tasks,
        plan_text=plan,
        repo="acme/repo",
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    assert result["status"] == "partial-failure"
    assert result["issues"] == []
    assert run_shell.calls == []
    assert "expected Task 2" in result["error"]


def test_decompose_creates_nothing_when_a_later_task_section_is_missing(tmp_path):
    """Same guarantee for the other pre-pass failure mode: Task 2 is numbered
    correctly but has no `### Task 2:` section in the plan."""
    plan = "# Some Plan\n\n### Task 1: First Component\n\nBody of task 1.\n"
    run_shell = _fake_run_shell([])

    result = decompose(
        tasks=_DECOMPOSE_TASKS,
        plan_text=plan,
        repo="acme/repo",
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    assert result["status"] == "partial-failure"
    assert result["issues"] == []
    assert run_shell.calls == []


def test_main_decompose_payload_creates_issues_and_appends_checklist(
    tmp_path, monkeypatch
):
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(_DECOMPOSE_PLAN)
    run_shell = _fake_run_shell(
        [
            "https://github.com/acme/repo/issues/10\n",
            "https://github.com/acme/repo/issues/11\n",
            '{"body": "Existing ticket body.\\n"}',
            "",
        ]
    )
    monkeypatch.setattr(breakdown, "_default_run_shell", run_shell)
    payload = json.dumps(
        {
            "tasks": _DECOMPOSE_TASKS,
            "threshold": 300,
            "plan_path": str(plan_path),
            "repo": "acme/repo",
            "tmp_dir": str(tmp_path),
            "ticket_number": 466,
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    captured = io.StringIO()
    monkeypatch.setattr("sys.stdout", captured)
    exit_code = breakdown.main([])
    assert exit_code == 0
    result = json.loads(captured.getvalue())
    assert result["status"] == "created"
    assert result["issues"] == [
        {"number": 10, "url": "https://github.com/acme/repo/issues/10"},
        {"number": 11, "url": "https://github.com/acme/repo/issues/11"},
    ]
    assert len(run_shell.calls) == 4


def test_main_override_payload_makes_zero_gh_calls(monkeypatch):
    run_shell = _fake_run_shell([])
    monkeypatch.setattr(breakdown, "_default_run_shell", run_shell)
    payload = json.dumps(
        {
            "tasks": [{"task": "Task 1: Only", "estimated_loc": 500, "files": []}],
            "threshold": 300,
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    captured = io.StringIO()
    monkeypatch.setattr("sys.stdout", captured)
    exit_code = breakdown.main([])
    assert exit_code == 0
    assert json.loads(captured.getvalue()) == {"decision": "override"}
    assert run_shell.calls == []


def test_main_reports_created_issues_when_append_checklist_fails(tmp_path, monkeypatch):
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(_DECOMPOSE_PLAN)
    run_shell = _fake_run_shell(
        [
            "https://github.com/acme/repo/issues/10\n",
            "https://github.com/acme/repo/issues/11\n",
            RuntimeError("gh: rate limited"),
        ]
    )
    monkeypatch.setattr(breakdown, "_default_run_shell", run_shell)
    payload = json.dumps(
        {
            "tasks": _DECOMPOSE_TASKS,
            "threshold": 300,
            "plan_path": str(plan_path),
            "repo": "acme/repo",
            "tmp_dir": str(tmp_path),
            "ticket_number": 466,
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    captured = io.StringIO()
    monkeypatch.setattr("sys.stdout", captured)
    exit_code = breakdown.main([])
    assert exit_code == 1
    result = json.loads(captured.getvalue())
    assert result["status"] == "partial-failure"
    assert result["issues"] == [
        {"number": 10, "url": "https://github.com/acme/repo/issues/10"},
        {"number": 11, "url": "https://github.com/acme/repo/issues/11"},
    ]
    assert "rate limited" in result["error"]


def test_main_partial_decompose_never_touches_the_parent_ticket(tmp_path, monkeypatch):
    """Ticket requirement: a failed decompose must not create further issues
    AND must not touch the original ticket's checklist. The suppression rests
    entirely on main()'s `if result["status"] == "created"` guard; every other
    main() test drives a fully successful decompose, so loosening that guard
    to a best-effort append would otherwise break nothing."""
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(_DECOMPOSE_PLAN)
    run_shell = _fake_run_shell(
        [
            "https://github.com/acme/repo/issues/10\n",
            RuntimeError("gh: rate limited"),
        ]
    )
    monkeypatch.setattr(breakdown, "_default_run_shell", run_shell)
    payload = json.dumps(
        {
            "tasks": _DECOMPOSE_TASKS,
            "threshold": 300,
            "plan_path": str(plan_path),
            "repo": "acme/repo",
            "tmp_dir": str(tmp_path),
            "ticket_number": 466,
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    captured = io.StringIO()
    monkeypatch.setattr("sys.stdout", captured)
    exit_code = breakdown.main([])
    assert exit_code == 1
    result = json.loads(captured.getvalue())
    assert result["status"] == "partial-failure"
    assert result["issues"] == [
        {"number": 10, "url": "https://github.com/acme/repo/issues/10"}
    ]
    assert len(run_shell.calls) == 2
    assert not any(cmd[:3] == ["gh", "issue", "edit"] for cmd in run_shell.calls)
    assert not any(cmd[:3] == ["gh", "issue", "view"] for cmd in run_shell.calls)


def test_main_reports_created_issues_when_checklist_json_malformed(
    tmp_path, monkeypatch
):
    """append_checklist()'s json.loads(...)["body"] can raise JSONDecodeError
    on a malformed `gh issue view` response -- not a RuntimeError. main()'s
    except clause around append_checklist() must catch that too, or the
    already-created issues vanish into the generic never-crash backstop."""
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(_DECOMPOSE_PLAN)
    run_shell = _fake_run_shell(
        [
            "https://github.com/acme/repo/issues/10\n",
            "https://github.com/acme/repo/issues/11\n",
            "not valid json",
        ]
    )
    monkeypatch.setattr(breakdown, "_default_run_shell", run_shell)
    payload = json.dumps(
        {
            "tasks": _DECOMPOSE_TASKS,
            "threshold": 300,
            "plan_path": str(plan_path),
            "repo": "acme/repo",
            "tmp_dir": str(tmp_path),
            "ticket_number": 466,
        }
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    captured = io.StringIO()
    monkeypatch.setattr("sys.stdout", captured)
    exit_code = breakdown.main([])
    assert exit_code == 1
    result = json.loads(captured.getvalue())
    assert result["status"] == "partial-failure"
    assert result["issues"] == [
        {"number": 10, "url": "https://github.com/acme/repo/issues/10"},
        {"number": 11, "url": "https://github.com/acme/repo/issues/11"},
    ]
    assert "checklist append failed" in result["error"]


def _load_dag():
    """Import epic-pickup's dag.py so the format contract is asserted against
    its REAL parsers, not a literal string we also wrote. breakdown.py
    duplicates dag.py's parsing assumptions by design (see its docstrings);
    string-equality assertions cannot catch a drift in those assumptions --
    that is exactly how the Blocked-By shadowing bug got in."""
    import importlib.util

    repo_root = pathlib.Path(__file__).resolve().parents[3]
    dag_path = repo_root / "epic-pickup" / "scripts" / "dag.py"
    spec = importlib.util.spec_from_file_location("_dag_for_test", dag_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_decompose_bodies_round_trip_through_dag_parse_blocked_by(tmp_path):
    dag = _load_dag()
    run_shell = _fake_run_shell(
        [
            "https://github.com/acme/repo/issues/10\n",
            "https://github.com/acme/repo/issues/11\n",
        ]
    )
    decompose(
        tasks=_DECOMPOSE_TASKS,
        plan_text=_DECOMPOSE_PLAN,
        repo="acme/repo",
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    first_body = (tmp_path / "issue-body-1.md").read_text()
    second_body = (tmp_path / "issue-body-2.md").read_text()
    assert dag.parse_blocked_by(first_body) == []
    assert dag.parse_blocked_by(second_body) == [10]


def test_blocked_by_line_is_not_shadowed_by_prose_in_the_plan_section(tmp_path):
    """dag.py's parse_blocked_by() uses .search(), which takes the LEFTMOST
    match. A plan section carrying its own 'Blocked By:' line (the idiomatic
    dependency convention in this repo -- real ticket bodies end with one)
    must not shadow the generated chain line."""
    dag = _load_dag()
    plan = (
        "# Some Plan\n\n### Task 1: First Component\n\nBody of task 1.\n\n"
        "### Task 2: Second Component\n\nBody of task 2.\n\nBlocked By: #999\n"
    )
    run_shell = _fake_run_shell(
        [
            "https://github.com/acme/repo/issues/10\n",
            "https://github.com/acme/repo/issues/11\n",
        ]
    )
    decompose(
        tasks=_DECOMPOSE_TASKS,
        plan_text=plan,
        repo="acme/repo",
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    second_body = (tmp_path / "issue-body-2.md").read_text()
    assert "Blocked By: #999" in second_body
    assert dag.parse_blocked_by(second_body) == [10]


def test_checklist_line_round_trips_through_dag_parse_children():
    dag = _load_dag()
    issue = {"number": 42, "url": "https://github.com/acme/repo/issues/42"}
    task = {"task": "Task 1: First Component", "estimated_loc": 100, "files": []}
    line = build_checklist_line(issue, task, 1)
    children = dag.parse_children(f"Some epic body.\n\n{line}\n")
    assert len(children) == 1
    assert children[0].number == 42
    assert children[0].label == "T1"


def test_decompose_rejects_malformed_task_string_without_creating_anything(tmp_path):
    run_shell = _fake_run_shell([])
    result = decompose(
        tasks=[{"task": "First Component", "estimated_loc": 100, "files": []}],
        plan_text=_DECOMPOSE_PLAN,
        repo="acme/repo",
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    assert result["status"] == "partial-failure"
    assert result["issues"] == []
    assert run_shell.calls == []
    assert "could not parse task number" in result["error"]
