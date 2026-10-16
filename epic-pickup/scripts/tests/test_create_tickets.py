import json
from typing import Any

import pytest
from create_tickets import create_tickets, main, validate

REPO = "o/r"


def _ticket(key: str, blocked_by: list[str] | None = None) -> dict[str, Any]:
    return {
        "key": key,
        "title": f"{key} — do {key}",
        "body": f"body {key}",
        "labels": ["enhancement"],
        "blocked_by": blocked_by or [],
    }


class FakeGh:
    """Issue #N gets database id N*100; fails on the command matching fail_on."""

    def __init__(self, existing: list[Any] | None = None, fail_on: str = ""):
        self.calls: list[list[str]] = []
        self.existing = existing or []
        self.fail_on = fail_on
        self.next_number = 10

    def __call__(self, cmd: list[str]) -> str:
        self.calls.append(cmd)
        joined = " ".join(cmd)
        if self.fail_on and self.fail_on in joined:
            raise RuntimeError(f"boom: {joined}")
        if "--paginate" in cmd:
            return json.dumps([self.existing])
        if cmd[:3] == ["gh", "issue", "create"]:
            self.next_number += 1
            return f"https://github.com/{REPO}/issues/{self.next_number}\n"
        if "--jq" in cmd:
            return str(int(cmd[2].rsplit("/", 1)[1]) * 100)
        return "{}"


def test_validate_accepts_dag_with_independent_and_multi_blocker_tickets():
    tickets = [_ticket("T1"), _ticket("T2"), _ticket("T3", ["T1", "T2"])]
    assert validate(tickets) == []


@pytest.mark.parametrize(
    ("tickets", "fragment"),
    [
        ([], "non-empty"),
        ([_ticket("T1"), _ticket("T1")], "duplicate key T1"),
        ([_ticket("T1", ["T2"]), _ticket("T2")], "blocker T2 must be listed before"),
        ([_ticket("T1", ["T1"])], "blocker T1 must be listed before"),
        ([{**_ticket("T1"), "body": " "}], "T1: missing body"),
        ([{**_ticket("T1"), "labels": "bug"}], "labels must be a list"),
        ([_ticket("T1"), _ticket("T2", ["T1", "T1"])], "T2: duplicate blocker"),
        ([{**_ticket("T1"), "title": "Add retry — T1"}], "must start with its key"),
        ([{**_ticket("T1"), "body": "x" * 65537}], "body exceeds 65536"),
    ],
)
def test_validate_rejects(tickets: list[Any], fragment: str):
    assert any(fragment in e for e in validate(tickets))


def test_creates_links_and_adds_every_blocker():
    gh = FakeGh()
    tickets = [_ticket("T1"), _ticket("T2"), _ticket("T3", ["T1", "T2"])]
    result = create_tickets(REPO, 5, tickets, gh)

    assert result["status"] == "created"
    assert [(i["key"], i["number"]) for i in result["issues"]] == [
        ("T1", 11),
        ("T2", 12),
        ("T3", 13),
    ]
    posts = [c for c in gh.calls if "POST" in c]
    assert [c[4] for c in posts if c[4].endswith("sub_issues")] == [
        f"repos/{REPO}/issues/5/sub_issues"
    ] * 3
    blocked = [c[6] for c in posts if c[4].endswith("blocked_by")]
    assert blocked == ["issue_id=1100", "issue_id=1200"]
    create = next(c for c in gh.calls if c[:3] == ["gh", "issue", "create"])
    assert "--title=T1 — do T1" in create and "--label=enhancement" in create


def test_refuses_epic_that_already_has_sub_issues():
    gh = FakeGh(existing=[{"number": 1}])
    result = create_tickets(REPO, 5, [_ticket("T1")], gh)
    assert result["status"] == "failed"
    assert "already has sub-issues" in result["error"]
    assert not any(c[:3] == ["gh", "issue", "create"] for c in gh.calls)


def test_invalid_payload_creates_nothing():
    gh = FakeGh()
    result = create_tickets(REPO, 5, [_ticket("T1", ["T9"])], gh)
    assert result["status"] == "failed"
    assert gh.calls == []


def test_partial_failure_reports_issues_created_so_far():
    gh = FakeGh(fail_on="issues/12/dependencies")
    tickets = [_ticket("T1"), _ticket("T2", ["T1"]), _ticket("T3")]
    result = create_tickets(REPO, 5, tickets, gh)
    assert result["status"] == "partial-failure"
    assert [i["number"] for i in result["issues"]] == [11, 12]
    assert "boom" in result["error"]


def test_failure_before_anything_is_created_is_failed():
    gh = FakeGh(fail_on="issue create")
    result = create_tickets(REPO, 5, [_ticket("T1")], gh)
    assert result == {"status": "failed", "error": result["error"]}


def test_failed_sub_issue_attach_reports_the_unattached_issue():
    gh = FakeGh(fail_on="sub_issue_id=")
    result = create_tickets(REPO, 5, [_ticket("T1"), _ticket("T2")], gh)
    assert result["status"] == "partial-failure"
    assert [i["number"] for i in result["issues"]] == [11]


@pytest.mark.parametrize(
    "stdin",
    [
        "not json",
        json.dumps({"repo": "bad repo", "epic": 5, "tickets": []}),
        json.dumps({"repo": REPO, "epic": True, "tickets": []}),
        json.dumps({"repo": REPO, "epic": 5}),
    ],
)
def test_main_always_prints_one_json_line(stdin: str, capsys: Any):
    assert main(stdin) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"


def test_main_rejects_repo_with_trailing_newline(capsys: Any):
    main(json.dumps({"repo": "o/r\n", "epic": 5, "tickets": [_ticket("T1")]}))
    assert "invalid repo" in json.loads(capsys.readouterr().out)["error"]
