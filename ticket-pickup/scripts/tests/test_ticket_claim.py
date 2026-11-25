import json

from ticket_claim import claim

REPO = "acme/widgets"


def _lookup(*projects):
    nodes = [
        {
            "id": f"item-{pid}",
            "project": {
                "id": pid,
                "field": {
                    "id": f"field-{pid}",
                    "options": [{"id": f"opt-{pid}", "name": name} for name in opts],
                },
            },
        }
        for pid, opts in projects
    ]
    return json.dumps(
        {"data": {"repository": {"issue": {"projectItems": {"nodes": nodes}}}}}
    )


class Shell:
    def __init__(self, lookup, fail=()):
        self.lookup, self.fail, self.calls = lookup, fail, []

    def __call__(self, cmd):
        self.calls.append(cmd)
        if cmd[:3] == ["gh", "issue", "edit"] and "assign" in self.fail:
            raise RuntimeError("boom")
        if cmd[:2] == ["gh", "api"]:
            if any("mutation" in a for a in cmd) and "move" in self.fail:
                raise RuntimeError("boom")
            if any("repository(owner" in a for a in cmd):
                return self.lookup
        return ""


def test_assigns_and_moves_each_project():
    shell = Shell(_lookup(("P1", ["Todo", "In Progress"]), ("P2", ["In Progress"])))
    result = claim(7, REPO, shell)
    assert result == {"assigned": True, "moved": ["P1", "P2"], "errors": []}
    assert shell.calls[0][-2:] == ["--add-assignee", "@me"]
    assert "option=opt-P1" in shell.calls[-2]


def test_no_project_items_still_assigns():
    result = claim(7, REPO, Shell(_lookup()))
    assert result == {"assigned": True, "moved": [], "errors": []}


def test_project_without_in_progress_option_is_reported_not_raised():
    result = claim(7, REPO, Shell(_lookup(("P1", ["Todo", "Done"]))))
    assert result["assigned"] and result["moved"] == []
    assert "In Progress" in result["errors"][0]


def test_assign_failure_does_not_block_project_move():
    result = claim(7, REPO, Shell(_lookup(("P1", ["In Progress"])), fail=("assign",)))
    assert not result["assigned"] and result["moved"] == ["P1"]
    assert result["errors"][0].startswith("assign:")


def test_move_failure_is_reported():
    result = claim(7, REPO, Shell(_lookup(("P1", ["In Progress"])), fail=("move",)))
    assert result["moved"] == [] and result["errors"][0].startswith("project P1:")


def test_unparseable_lookup_is_reported():
    result = claim(7, REPO, Shell("not json"))
    assert result["assigned"] and result["errors"][0].startswith("project lookup:")
