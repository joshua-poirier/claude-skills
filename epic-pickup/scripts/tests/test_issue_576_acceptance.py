"""Acceptance tests for #576 (epic_node.py prepare)."""

from epic_node import prepare

REPO = "o/r"
BAD = "576-a→b"


def make_shell(responses, show):
    calls = []
    shown = iter(show)

    def shell(cmd):
        calls.append(list(cmd))
        if cmd == ["git", "branch", "--show-current"]:
            return next(shown)
        result = responses.get(tuple(cmd), "")
        if isinstance(result, Exception):
            raise result
        return result

    return shell, calls


def test_dirty_tree_halts_before_any_checkout():
    """test_epic_node.py covers dirty tree"""
    shell, calls = make_shell({("git", "status", "--porcelain"): " M a.py\n"}, [])
    result = prepare(576, REPO, "main", shell)
    assert result["status"] == "halt"
    assert result["reason"] == "dirty-tree"
    assert not any(c[:2] == ["git", "checkout"] for c in calls)


def test_first_node_detaches_at_origin_main():
    """first node detaches at origin/main with ticket_base: origin/main"""
    shell, calls = make_shell({}, ["576-foo\n"])
    result = prepare(576, REPO, "main", shell)
    assert ["git", "checkout", "--detach", "origin/main"] in calls
    assert result["status"] == "ready"
    assert result["ticket_base"] == "origin/main"


def test_later_node_checks_out_base():
    """later node checks out the base"""
    shell, calls = make_shell({}, ["576-foo\n"])
    result = prepare(576, REPO, "575-prev", shell)
    assert ["git", "checkout", "575-prev"] in calls
    assert ["git", "checkout", "--detach", "origin/main"] not in calls
    assert result["ticket_base"] == "575-prev"


def test_existing_valid_linked_branch_reused():
    """existing valid linked branch reused"""
    listing = ("gh", "issue", "develop", "576", "--repo", REPO, "--list")
    shell, calls = make_shell({listing: "576-good\thttps://x\n"}, ["576-good\n"])
    result = prepare(576, REPO, "main", shell)
    assert ["git", "checkout", "576-good"] in calls
    assert not any("--checkout" in c for c in calls)
    assert result["branch"] == "576-good"


def test_no_linked_branch_runs_develop_checkout():
    """no linked branch -> gh issue develop ... --checkout"""
    shell, calls = make_shell({}, ["576-foo\n"])
    prepare(576, REPO, "main", shell)
    expected = ["gh", "issue", "develop", "576", "--repo", REPO]
    expected += ["--base", "main", "--checkout"]
    assert expected in calls


def test_branch_without_ticket_prefix_halts():
    """branch not starting with N-"""
    shell, _ = make_shell({}, ["feature-x\n"])
    result = prepare(576, REPO, "main", shell)
    assert result["status"] == "halt"
    assert result["reason"] == "unexpected-branch-name"


def recreate(title):
    view = ("gh", "issue", "view", "576", "--repo", REPO)
    view += ("--json", "title", "-q", ".title")
    rev = ("git", "rev-list", "--count", f"origin/main..{BAD}")
    return {view: title + "\n", rev: "0\n"}


def test_non_ascii_name_without_commits_recreated_with_slug():
    """non-ASCII name with 0 commits recreated with the expected slug"""
    new = "576-add-node"
    shell, calls = make_shell(recreate("Add Node"), [BAD + "\n", new + "\n"])
    result = prepare(576, REPO, "main", shell)
    name_calls = [c for c in calls if "--name" in c]
    assert len(name_calls) == 1
    assert name_calls[0][name_calls[0].index("--name") + 1] == new
    assert result["status"] == "ready"
    assert result["branch"] == new
    assert result["recreated_from"] == BAD


def test_non_ascii_name_with_commits_halts_without_name_call():
    """non-ASCII name with commits -> bad-name-has-commits, no --name call"""
    rev = ("git", "rev-list", "--count", f"origin/main..{BAD}")
    shell, calls = make_shell({rev: "3\n"}, [BAD + "\n"])
    result = prepare(576, REPO, "main", shell)
    assert result["reason"] == "bad-name-has-commits"
    assert not any("--name" in c for c in calls)


def test_title_without_ascii_alphanumerics_yields_node():
    """a title with no ASCII letters or digits yields N-node"""
    new = "576-node"
    shell, calls = make_shell(recreate("— → É"), [BAD + "\n", new + "\n"])
    result = prepare(576, REPO, "main", shell)
    assert result["branch"] == new
    assert any(c[c.index("--name") + 1] == new for c in calls if "--name" in c)


def test_branch_and_base_are_separate_argv_elements():
    """every git/gh call receives branch and base as separate argv elements"""
    new = "576-add-node"
    base = "575-prev"
    rev = ("git", "rev-list", "--count", f"{base}..{BAD}")
    view = ("gh", "issue", "view", "576", "--repo", REPO)
    view += ("--json", "title", "-q", ".title")
    shell, calls = make_shell(
        {view: "Add Node\n", rev: "0\n"}, [BAD + "\n", new + "\n"]
    )
    prepare(576, REPO, base, shell)
    assert calls
    for c in calls:
        assert all(isinstance(a, str) for a in c)
        if "--base" in c:
            assert c[c.index("--base") + 1] == base
        if "--name" in c:
            assert c[c.index("--name") + 1] == new
        if c[:2] == ["git", "checkout"]:
            assert c[2:] == [base]
