import io
import json
import pathlib
import subprocess
import sys as _sys

import breakdown
import pytest
from breakdown import (
    create_issue,
    decide,
    decompose,
    extract_task_section,
    fold_zero_loc,
    link_issue,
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
    The decompose path is covered by the in-process
    test_main_decompose_payload_creates_and_links_issues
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


_GUARD_OK = ["0\n"]


def test_check_not_decomposed_returns_none_when_no_sub_issues():
    run_shell = _fake_run_shell(["0\n"])
    assert (
        breakdown.check_not_decomposed(
            repo="acme/repo", ticket=466, run_shell=run_shell
        )
        is None
    )
    assert run_shell.calls == [
        [
            "gh",
            "api",
            "repos/acme/repo/issues/466/sub_issues?per_page=1",
            "--jq",
            "length",
        ]
    ]


def test_check_not_decomposed_already_decomposed():
    run_shell = _fake_run_shell(["1\n"])
    assert (
        breakdown.check_not_decomposed(
            repo="acme/repo", ticket=466, run_shell=run_shell
        )
        == "already-decomposed"
    )


def test_check_not_decomposed_unverifiable_on_gh_failure():
    run_shell = _fake_run_shell([RuntimeError("gh: 502")])
    result = breakdown.check_not_decomposed(
        repo="acme/repo", ticket=466, run_shell=run_shell
    )
    assert result.startswith("guard-unverifiable: ")
    assert "502" in result


def test_check_not_decomposed_unverifiable_on_garbage():
    run_shell = _fake_run_shell(["not a number\n"])
    result = breakdown.check_not_decomposed(
        repo="acme/repo", ticket=466, run_shell=run_shell
    )
    assert result.startswith("guard-unverifiable: ")


def _run_main_stdin_decompose(tmp_path, monkeypatch, run_shell):
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(_DECOMPOSE_PLAN)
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
    return breakdown.main([]), json.loads(captured.getvalue())


def test_main_stdin_already_decomposed_creates_nothing(tmp_path, monkeypatch):
    run_shell = _fake_run_shell(["2\n"])
    exit_code, result = _run_main_stdin_decompose(tmp_path, monkeypatch, run_shell)
    assert exit_code == 1
    assert result["status"] == "failed"
    assert result["error"] == "already-decomposed"
    assert len(run_shell.calls) == 1
    assert not any(cmd[:3] == ["gh", "issue", "create"] for cmd in run_shell.calls)


def test_main_stdin_guard_unverifiable_creates_nothing(tmp_path, monkeypatch):
    run_shell = _fake_run_shell([RuntimeError("gh down")])
    exit_code, result = _run_main_stdin_decompose(tmp_path, monkeypatch, run_shell)
    assert exit_code == 1
    assert result["status"] == "failed"
    assert result["error"].startswith("guard-unverifiable: ")
    assert "gh down" in result["error"]
    assert len(run_shell.calls) == 1
    assert not any(cmd[:3] == ["gh", "issue", "create"] for cmd in run_shell.calls)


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

# Per task: gh issue create, id lookup, sub-issue POST, (task 2+) blocked_by POST.
_TASK1_GH = ["https://github.com/acme/repo/issues/10\n", "1010\n", "{}"]
_TASK2_GH = ["https://github.com/acme/repo/issues/11\n", "1011\n", "{}", "{}"]


def test_decompose_creates_issues_chained_in_plan_order(tmp_path):
    run_shell = _fake_run_shell(_TASK1_GH + _TASK2_GH)
    result = decompose(
        tasks=_DECOMPOSE_TASKS,
        plan_text=_DECOMPOSE_PLAN,
        repo="acme/repo",
        parent=466,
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
    assert first_body.startswith("### Task 1: First Component")
    assert second_body.startswith("### Task 2: Second Component")
    assert "Blocked By" not in first_body + second_body
    api_calls = [cmd[2:] for cmd in run_shell.calls if cmd[1] == "api"]
    assert api_calls == [
        ["repos/acme/repo/issues/10", "--jq", ".id"],
        [
            "-X",
            "POST",
            "repos/acme/repo/issues/466/sub_issues",
            "-F",
            "sub_issue_id=1010",
        ],
        ["repos/acme/repo/issues/11", "--jq", ".id"],
        [
            "-X",
            "POST",
            "repos/acme/repo/issues/466/sub_issues",
            "-F",
            "sub_issue_id=1011",
        ],
        [
            "-X",
            "POST",
            "repos/acme/repo/issues/11/dependencies/blocked_by",
            "-F",
            "issue_id=1010",
        ],
    ]


def test_decompose_reports_issue_whose_linking_failed(tmp_path):
    """An issue created on GitHub but not yet linked to the parent must
    still be reported -- otherwise it is a silent orphan."""
    run_shell = _fake_run_shell(_TASK1_GH[:1] + [RuntimeError("gh: 404")])
    result = decompose(
        tasks=_DECOMPOSE_TASKS,
        plan_text=_DECOMPOSE_PLAN,
        repo="acme/repo",
        parent=466,
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    assert result == {
        "status": "partial-failure",
        "issues": [{"number": 10, "url": "https://github.com/acme/repo/issues/10"}],
        "error": "gh: 404",
    }


def test_link_issue_skips_blocked_by_for_first_task():
    run_shell = _fake_run_shell(["1010\n", "{}"])
    assert (
        link_issue(
            repo="acme/repo",
            parent=466,
            number=10,
            blocked_by_id=None,
            run_shell=run_shell,
        )
        == 1010
    )
    assert len(run_shell.calls) == 2


def test_decompose_reports_created_issues_when_file_write_raises_oserror(tmp_path):
    """create_issue's os.makedirs/open calls can raise OSError, not just
    RuntimeError. A pre-existing directory at the second body-file path makes
    the second issue's `open(..., "w")` raise IsADirectoryError (an OSError
    subclass) without any monkeypatching. decompose() must still report the
    issue already created for task 1 rather than losing it to a too-narrow
    except clause."""
    (tmp_path / "issue-body-2.md").mkdir()
    run_shell = _fake_run_shell(_TASK1_GH)
    result = decompose(
        tasks=_DECOMPOSE_TASKS,
        plan_text=_DECOMPOSE_PLAN,
        repo="acme/repo",
        parent=466,
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    assert result["status"] == "partial-failure"
    assert result["issues"] == [
        {"number": 10, "url": "https://github.com/acme/repo/issues/10"}
    ]
    assert "error" in result


def test_decompose_stops_on_first_gh_failure_and_reports_created_so_far(tmp_path):
    run_shell = _fake_run_shell(_TASK1_GH + [RuntimeError("gh: rate limited")])
    result = decompose(
        tasks=_DECOMPOSE_TASKS,
        plan_text=_DECOMPOSE_PLAN,
        repo="acme/repo",
        parent=466,
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    assert result["status"] == "partial-failure"
    assert result["issues"] == [
        {"number": 10, "url": "https://github.com/acme/repo/issues/10"}
    ]
    assert "rate limited" in result["error"]
    assert len(run_shell.calls) == 4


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
        parent=466,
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
        parent=466,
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
        parent=466,
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    assert result["status"] == "partial-failure"
    assert result["issues"] == []
    assert run_shell.calls == []


def test_main_decompose_payload_creates_and_links_issues(tmp_path, monkeypatch):
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(_DECOMPOSE_PLAN)
    run_shell = _fake_run_shell(_GUARD_OK + _TASK1_GH + _TASK2_GH)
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
    assert len(run_shell.calls) == 8
    assert not any(cmd[:3] == ["gh", "issue", "edit"] for cmd in run_shell.calls)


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


def test_main_partial_decompose_reports_created_issues(tmp_path, monkeypatch):
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(_DECOMPOSE_PLAN)
    run_shell = _fake_run_shell(
        _GUARD_OK + _TASK1_GH + [RuntimeError("gh: rate limited")]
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
    assert len(run_shell.calls) == 5


def _load_dag():
    """Import epic-pickup's dag.py so the format contract is asserted against
    its REAL parsers, not a literal string we also wrote."""
    import importlib.util

    repo_root = pathlib.Path(__file__).resolve().parents[3]
    dag_path = repo_root / "epic-pickup" / "scripts" / "dag.py"
    spec = importlib.util.spec_from_file_location("_dag_for_test", dag_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_issue_title_label_round_trips_through_dag(tmp_path):
    """dag.py resolves Waves-table "T<n>" references from sub-issue titles."""
    dag = _load_dag()
    run_shell = _fake_run_shell(_TASK1_GH + _TASK2_GH)
    decompose(
        tasks=_DECOMPOSE_TASKS,
        plan_text=_DECOMPOSE_PLAN,
        repo="acme/repo",
        parent=466,
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    titles = [
        cmd[cmd.index("--title") + 1] for cmd in run_shell.calls if "--title" in cmd
    ]
    children = dag.children_from_sub_issues(
        [{"number": n, "title": t} for n, t in zip([10, 11], titles, strict=True)]
    )
    assert [c.label for c in children] == ["T1", "T2"]


def test_decompose_rejects_malformed_task_string_without_creating_anything(tmp_path):
    run_shell = _fake_run_shell([])
    result = decompose(
        tasks=[{"task": "First Component", "estimated_loc": 100, "files": []}],
        plan_text=_DECOMPOSE_PLAN,
        repo="acme/repo",
        parent=466,
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    assert result["status"] == "partial-failure"
    assert result["issues"] == []
    assert run_shell.calls == []
    assert "could not parse task number" in result["error"]


_FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "breakdown"


def _fx(name: str) -> str:
    return str(_FIXTURES / f"{name}.json")


def _main(monkeypatch, argv, responses):
    run_shell = _fake_run_shell(responses)
    monkeypatch.setattr(breakdown, "_default_run_shell", run_shell)
    captured = io.StringIO()
    monkeypatch.setattr("sys.stdout", captured)
    exit_code = breakdown.main(argv)
    return exit_code, json.loads(captured.getvalue()), run_shell


def _decompose_argv(tmp_path, fixture, plan_text=_DECOMPOSE_PLAN):
    plan_path = tmp_path / "plan.md"
    if plan_text is not None:
        plan_path.write_text(plan_text)
    return [
        "--gate-file",
        _fx(fixture),
        "--plan-path",
        str(plan_path),
        "--repo",
        "acme/repo",
        "--ticket",
        "466",
        "--tmp-dir",
        str(tmp_path),
    ]


def _no_create(run_shell):
    return not any(cmd[:3] == ["gh", "issue", "create"] for cmd in run_shell.calls)


def test_decide_single_task_overrides(monkeypatch):
    code, out, rs = _main(
        monkeypatch, ["--gate-file", _fx("gate-one-task"), "--decide"], []
    )
    assert code == 0
    assert out == {
        "decision": "override",
        "threshold": 300,
        "estimated_loc_total": 120,
        "per_task_loc": [120],
    }
    assert rs.calls == []


def test_decide_two_small_tasks_decomposes(monkeypatch):
    code, out, rs = _main(
        monkeypatch, ["--gate-file", _fx("gate-two-small"), "--decide"], []
    )
    assert code == 0
    assert out["decision"] == "decompose"
    assert out["per_task_loc"] == [100, 120]
    assert rs.calls == []


def test_decide_task_at_threshold_overrides(monkeypatch):
    code, out, rs = _main(
        monkeypatch, ["--gate-file", _fx("gate-at-threshold"), "--decide"], []
    )
    assert code == 0
    assert out["decision"] == "override"
    assert rs.calls == []


def test_decide_reports_ascending_order_for_descending_file(monkeypatch):
    _, out, _ = _main(
        monkeypatch, ["--gate-file", _fx("gate-descending"), "--decide"], []
    )
    assert out["per_task_loc"] == [100, 120]


def test_gate_file_decompose_creates_in_ascending_order(tmp_path, monkeypatch):
    argv = _decompose_argv(tmp_path, "gate-descending")
    code, out, rs = _main(monkeypatch, argv, _GUARD_OK + _TASK1_GH + _TASK2_GH)
    assert code == 0
    assert out["status"] == "created"
    titles = [c[c.index("--title") + 1] for c in rs.calls if "--title" in c]
    assert titles == ["T1 — First Component", "T2 — Second Component"]


@pytest.mark.parametrize("fixture", ["gate-gap", "gate-sum-mismatch"])
def test_gate_file_invalid_fails_without_gh(tmp_path, monkeypatch, fixture):
    code, out, rs = _main(monkeypatch, _decompose_argv(tmp_path, fixture), [])
    assert code == 1
    assert out["status"] == "failed"
    assert rs.calls == []
    code, out, rs = _main(monkeypatch, ["--gate-file", _fx(fixture), "--decide"], [])
    assert code == 1
    assert out["status"] == "failed"
    assert rs.calls == []


def test_gate_file_already_decomposed_creates_nothing(tmp_path, monkeypatch):
    code, out, rs = _main(
        monkeypatch, _decompose_argv(tmp_path, "gate-two-small"), ["1\n"]
    )
    assert code == 1
    assert out["error"] == "already-decomposed"
    assert _no_create(rs)


def test_gate_file_guard_unverifiable_creates_nothing(tmp_path, monkeypatch):
    argv = _decompose_argv(tmp_path, "gate-two-small")
    code, out, rs = _main(monkeypatch, argv, [RuntimeError("gh down")])
    assert code == 1
    assert out["error"].startswith("guard-unverifiable: ")
    assert _no_create(rs)


def test_gate_file_guard_runs_before_plan_is_read(tmp_path, monkeypatch):
    argv = _decompose_argv(tmp_path, "gate-two-small", plan_text=None)
    code, out, rs = _main(monkeypatch, argv, ["1\n"])
    assert code == 1
    assert out["error"] == "already-decomposed"
    assert _no_create(rs)


def test_load_gate_sorts_numerically(tmp_path):
    gate = {
        "threshold": 300,
        "estimated_loc_total": 100,
        "tasks": [
            {"task": f"Task {n}: X", "estimated_loc": 10, "files": []}
            for n in range(10, 0, -1)
        ],
    }
    p = tmp_path / "g.json"
    p.write_text(json.dumps(gate))
    tasks, threshold, total = breakdown.load_gate(str(p))
    assert [int(t["task"].split(":")[0].split()[1]) for t in tasks] == list(
        range(1, 11)
    )
    assert (threshold, total) == (300, 100)


def test_load_gate_strips_verbatim_heading_prefix(tmp_path):
    p = tmp_path / "g.json"
    p.write_text(
        json.dumps(
            _gate(
                tasks=[
                    _task(task="### Task 1: A", estimated_loc=10),
                    _task(task="## Task 2: B", estimated_loc=10),
                ]
            )
        )
    )
    tasks, _, _ = breakdown.load_gate(str(p))
    assert [t["task"] for t in tasks] == ["Task 1: A", "Task 2: B"]


def test_decide_accepts_heading_prefixed_names(tmp_path, monkeypatch):
    p = tmp_path / "g.json"
    p.write_text(
        json.dumps(
            _gate(
                tasks=[
                    _task(task="### Task 1: A", estimated_loc=10),
                    _task(task="### Task 2: B", estimated_loc=10),
                ]
            )
        )
    )
    code, out, _ = _main(monkeypatch, ["--gate-file", str(p), "--decide"], [])
    assert code == 0
    assert out["decision"] == "decompose"
    assert out["per_task_loc"] == [10, 10]


def test_decide_without_gate_file_fails(monkeypatch):
    code, out, rs = _main(monkeypatch, ["--decide"], [])
    assert code == 1
    assert out["status"] == "failed"
    assert rs.calls == []


def test_gate_file_missing_flags_fails_without_gh(monkeypatch):
    code, out, rs = _main(monkeypatch, ["--gate-file", _fx("gate-two-small")], [])
    assert code == 1
    assert out["status"] == "failed"
    for flag in ("--plan-path", "--repo", "--ticket", "--tmp-dir"):
        assert flag in out["error"]
    assert rs.calls == []


def test_main_unknown_flag_prints_failed_json(monkeypatch):
    code, out, rs = _main(monkeypatch, ["--bogus"], [])
    assert code == 1
    assert out["status"] == "failed"
    assert rs.calls == []


def test_decide_accepts_producer_shape(monkeypatch):
    code, out, rs = _main(
        monkeypatch, ["--gate-file", _fx("gate-producer-shape"), "--decide"], []
    )
    assert code == 0
    assert out["decision"] == "decompose"
    assert out["per_task_loc"] == [100, 80, 150]
    assert rs.calls == []


def _gate(**over):
    base = {
        "threshold": 300,
        "estimated_loc_total": 20,
        "tasks": [
            {"task": "Task 1: A", "estimated_loc": 10, "files": ["a"]},
            {"task": "Task 2: B", "estimated_loc": 10, "files": ["b"]},
        ],
    }
    return {**base, **over}


def _task(**over):
    return {"task": "Task 1: A", "estimated_loc": 20, "files": ["a"], **over}


@pytest.mark.parametrize(
    "content",
    [
        None,
        "{not json",
        _gate(threshold=True),
        _gate(estimated_loc_total=True),
        _gate(estimated_loc_total=None, tasks=[]),
        _gate(tasks=[]),
        _gate(tasks=["Task 1: A"]),
        _gate(tasks=[_task(task=1)]),
        _gate(tasks=[_task(task="First")]),
        _gate(tasks=[_task(task="### First")]),
        _gate(
            estimated_loc_total=40,
            tasks=[_task(estimated_loc=20), _task(task="Task 1: B", estimated_loc=20)],
        ),
        _gate(tasks=[_task(estimated_loc="20")]),
        _gate(tasks=[_task(files="a")]),
        _gate(estimated_loc_total=-5, tasks=[_task(estimated_loc=-5)]),
        "[]",
        _gate(estimated_loc_total=20, tasks=[_task(files=[1])]),
    ],
    ids=[
        "missing-path",
        "malformed-json",
        "bool-threshold",
        "bool-total",
        "estimator-failure",
        "empty-tasks",
        "entry-not-dict",
        "non-str-task",
        "no-task-prefix",
        "heading-no-task-prefix",
        "duplicate-numbers",
        "non-int-loc",
        "non-list-files",
        "negative-loc",
        "non-object-json",
        "non-str-file-item",
    ],
)
def test_load_gate_rejects_invalid(tmp_path, content):
    path = tmp_path / "g.json"
    if content is not None:
        path.write_text(content if isinstance(content, str) else json.dumps(content))
    with pytest.raises(ValueError):
        breakdown.load_gate(str(path))


def test_help_exits_zero(capsys):
    assert breakdown.main(["--help"]) == 0
    assert "--gate-file" in capsys.readouterr().out


@pytest.mark.parametrize("prefix", ["## ", "### ", "#### "])
def test_decompose_heading_prefix_accepted(tmp_path, prefix):
    tasks = [
        {"task": f"{prefix}Task 1: Plugin scaffold", "estimated_loc": 1, "files": []}
    ]
    result = decompose(
        tasks=tasks,
        plan_text="### Task 1: Plugin scaffold\nbody\n",
        repo="acme/repo",
        parent=466,
        tmp_dir=str(tmp_path),
        run_shell=_fake_run_shell(_TASK1_GH),
    )
    assert "could not parse task number" not in str(result.get("error", ""))


def test_decompose_non_task_heading_still_rejected(tmp_path):
    tasks = [{"task": "### Step 1: Plugin scaffold", "estimated_loc": 1, "files": []}]
    result = decompose(
        tasks=tasks,
        plan_text="x",
        repo="acme/repo",
        parent=466,
        tmp_dir=str(tmp_path),
        run_shell=_fake_run_shell([]),
    )
    assert result["status"] == "partial-failure"
    assert "could not parse task number" in result["error"]


def _locs(*locs):
    return [
        {"task": f"Task {i}: T{i}", "estimated_loc": n, "files": []}
        for i, n in enumerate(locs, start=1)
    ]


@pytest.mark.parametrize(
    ("locs", "groups"),
    [
        ([150, 150, 0], [[0], [1, 2]]),
        ([0, 150, 150], [[0, 1], [2]]),
        ([150, 0, 0, 150], [[0, 1, 2], [3]]),
        ([150, 0, 150], [[0, 1], [2]]),
        ([0, 0], [[0, 1]]),
        ([], []),
    ],
)
def test_fold_zero_loc_groups(locs, groups):
    assert fold_zero_loc(_locs(*locs)) == groups


def test_decide_ignores_zero_loc_tasks():
    assert decide(_locs(150, 0), threshold=300) == "override"
    assert decide(_locs(150, 150, 0), threshold=300) == "decompose"


_THREE_TASK_PLAN = "".join(
    f"### Task {i}: {d}\n\nbody {i}\n\n"
    for i, d in enumerate(["One", "Two", "Full verification"], start=1)
)


def test_decompose_folds_zero_loc_task_into_previous_issue(tmp_path, capsys):
    run_shell = _fake_run_shell(_TASK1_GH + _TASK2_GH)
    result = decompose(
        tasks=_locs(150, 150, 0),
        plan_text=_THREE_TASK_PLAN,
        repo="acme/repo",
        parent=1,
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    assert result["status"] == "created" and len(result["issues"]) == 2
    creates = [c for c in run_shell.calls if c[1] == "issue"]
    assert [c[c.index("--title") + 1] for c in creates] == ["T1 — T1", "T2 — T2"]
    body2 = (tmp_path / "issue-body-2.md").read_text()
    assert "### Task 2:" in body2 and "### Task 3:" in body2
    assert "3 plan tasks folded to 2 issues: Task 3 -> T2" in capsys.readouterr().err


def test_decompose_prepends_leading_zero_loc_task_to_next_issue(tmp_path):
    run_shell = _fake_run_shell(_TASK1_GH + _TASK2_GH)
    decompose(
        tasks=_locs(0, 150, 150),
        plan_text=_THREE_TASK_PLAN,
        repo="acme/repo",
        parent=1,
        tmp_dir=str(tmp_path),
        run_shell=run_shell,
    )
    body1 = (tmp_path / "issue-body-1.md").read_text()
    assert body1.startswith("### Task 1:") and "### Task 2:" in body1
    creates = [c for c in run_shell.calls if c[1] == "issue"]
    assert creates[0][creates[0].index("--title") + 1] == "T1 — T2"
