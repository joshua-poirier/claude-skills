import io
import json

import breakdown
import pytest

PLAN = """# Plan

### Task 1: First Component

one

### Task 2: Second Component

two
"""


def _task(n, name, loc):
    return {"task": f"Task {n}: {name}", "estimated_loc": loc, "files": ["x.py"]}


class Shell:
    def __init__(self, guard):
        self.guard = guard
        self.calls = []
        self.next_issue = 100

    def __call__(self, cmd):
        self.calls.append(cmd)
        if "sub_issues?per_page=1" in cmd[2]:
            if isinstance(self.guard, Exception):
                raise self.guard
            return self.guard
        if cmd[:3] == ["gh", "issue", "create"]:
            self.next_issue += 1
            return f"https://github.com/acme/repo/issues/{self.next_issue}\n"
        if cmd[:2] == ["gh", "api"] and "--jq" in cmd:
            return "9001\n"
        return ""

    def creates(self):
        return [c for c in self.calls if c[:3] == ["gh", "issue", "create"]]


def _run(tmp_path, monkeypatch, tasks, total, guard="0\n"):
    gate = tmp_path / "gate.json"
    gate.write_text(
        json.dumps({"threshold": 300, "estimated_loc_total": total, "tasks": tasks})
    )
    plan = tmp_path / "plan.md"
    plan.write_text(PLAN)
    shell = Shell(guard)
    monkeypatch.setattr(breakdown, "_default_run_shell", shell)
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    code = breakdown.main(
        [
            "--gate-file",
            str(gate),
            "--plan-path",
            str(plan),
            "--repo",
            "acme/repo",
            "--ticket",
            "7",
            "--tmp-dir",
            str(tmp_path / "tmp"),
        ]
    )
    return code, json.loads(out.getvalue()), shell


def test_loc_descending_gate_file_creates_issues_in_ascending_task_order(
    tmp_path, monkeypatch
):
    """A test passes tasks in LOC-descending order via `--gate-file` and asserts
    issues are created in ascending task order."""
    tasks = [_task(2, "Second Component", 120), _task(1, "First Component", 100)]
    code, result, shell = _run(tmp_path, monkeypatch, tasks, 220)
    assert code == 0
    assert result["status"] == "created"
    titles = [c[c.index("--title") + 1] for c in shell.creates()]
    assert len(titles) == 2
    assert titles[0].startswith("T1") and "First Component" in titles[0]
    assert titles[1].startswith("T2") and "Second Component" in titles[1]


@pytest.mark.parametrize(
    "tasks,total",
    [
        ([_task(1, "A", 100), _task(3, "B", 120)], 220),
        ([_task(1, "A", 100), _task(2, "B", 120)], 999),
    ],
    ids=["numbering-gap", "sum-mismatch"],
)
def test_invalid_gate_fails_without_creating(tmp_path, monkeypatch, tasks, total):
    """Tests cover a gap in task numbering and a sum mismatch -> `failed`, zero
    creates."""
    code, result, shell = _run(tmp_path, monkeypatch, tasks, total)
    assert code == 1
    assert result["status"] == "failed"
    assert result["error"]
    assert shell.creates() == []


@pytest.mark.parametrize(
    "guard,expected",
    [("2\n", "already-decomposed"), (RuntimeError("gh down"), "guard-unverifiable")],
    ids=["already-decomposed", "guard-unverifiable"],
)
def test_guard_failure_makes_no_gh_issue_create_calls(
    tmp_path, monkeypatch, guard, expected
):
    """Tests cover `already-decomposed` and `guard-unverifiable` -> zero
    `gh issue create` calls."""
    tasks = [_task(1, "First Component", 100), _task(2, "Second Component", 120)]
    code, result, shell = _run(tmp_path, monkeypatch, tasks, 220, guard=guard)
    assert code == 1
    assert result["status"] == "failed"
    assert result["error"].startswith(expected)
    assert shell.creates() == []
