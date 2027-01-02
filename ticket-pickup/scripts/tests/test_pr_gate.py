import json
import subprocess

import pr_gate
import pytest

REQUIRED_RULES = "build\nlint\n"
HEAD = "a" * 40
OTHER = "b" * 40
NO_CHECKS = "no required checks reported on the 'b' branch"


def _result(stdout="", rc=0, stderr=""):
    return subprocess.CompletedProcess([], rc, stdout, stderr)


def _view(sha=HEAD):
    view = {"baseRefName": "main", "headRefOid": sha, "isDraft": False}
    return _result(json.dumps(view))


def _checks(*pairs, rc=0):
    return _result(json.dumps([{"name": n, "bucket": b} for n, b in pairs]), rc)


class Fake:
    # Answers by argv prefix; each queue repeats its last entry.
    def __init__(self, checks=(), view=None, rules=None, classic=None, remote=HEAD):
        self.queues = {
            ("gh", "pr", "view"): list(view or [_view()]),
            ("gh", "api", "--paginate"): [rules or _result(REQUIRED_RULES)],
            ("gh", "api", "repos/o/r/branches/main"): [classic or _result()],
            ("gh", "pr", "checks"): list(checks),
            ("git", "rev-parse"): [_result(HEAD + "\n")],
            ("git", "ls-remote"): [_result(f"{remote}\trefs/heads/b\n")],
        }
        self.calls = []
        self.now = 0.0
        self.sleeps = 0

    def shell(self, argv):
        self.calls.append(argv)
        for prefix, queue in self.queues.items():
            if tuple(argv[: len(prefix)]) == prefix:
                return queue.pop(0) if len(queue) > 1 else queue[0]
        raise AssertionError(argv)

    def sleep(self, seconds):
        self.sleeps += 1
        self.now += seconds

    def ci(self):
        return pr_gate.ci("o/r", "b", self.shell, self.sleep, lambda: self.now)


def test_ci_passed():
    assert Fake([_checks(("build", "pass"), ("lint", "skipping"))]).ci() == "passed"


@pytest.mark.parametrize("bucket", ["fail", "cancel"])
def test_ci_failed(bucket, capsys):
    fake = Fake([_checks(("build", bucket), ("lint", "pending"), rc=8)])
    assert fake.ci() == "failed"
    assert fake.sleeps == 0
    assert "build" in capsys.readouterr().err


def test_ci_none():
    fake = Fake(rules=_result())
    assert fake.ci() == "none"
    assert not [c for c in fake.calls if c[:3] == ["gh", "pr", "checks"]]


def test_ci_classic_protection_counts():
    fake = Fake(
        [_checks(("build", "pass"))], rules=_result(), classic=_result("build\n")
    )
    assert fake.ci() == "passed"


def test_ci_pending_then_passed():
    fake = Fake(
        [
            _checks(("build", "pending"), ("lint", "pass"), rc=8),
            _checks(("build", "pass"), ("lint", "pass")),
        ]
    )
    assert fake.ci() == "passed"
    assert fake.sleeps == 1


def _assert_inconclusive_at_limit(checks, capsys):
    fake = Fake([checks])
    assert fake.ci() == "inconclusive"
    assert fake.now >= pr_gate.CI_WAIT_MINUTES * 60
    assert "lint" in capsys.readouterr().err


def test_ci_unregistered_check_waits(capsys):
    _assert_inconclusive_at_limit(_result(rc=1, stderr=NO_CHECKS), capsys)


def test_ci_one_required_context_missing_is_not_passed(capsys):
    _assert_inconclusive_at_limit(_checks(("build", "pass")), capsys)


def test_ci_old_head_is_not_read():
    fake = Fake(
        [_checks(("build", "fail"), ("lint", "pass"), rc=1)],
        view=[_view(), _view(OTHER), _view()],
    )
    stale_answer = _checks(("build", "pass"), ("lint", "pass"))

    def shell(argv):
        views = sum(c[:3] == ["gh", "pr", "view"] for c in fake.calls)
        if argv[:3] == ["gh", "pr", "checks"] and views < 3:
            return stale_answer
        return Fake.shell(fake, argv)

    fake.shell = shell
    assert fake.ci() == "failed"
    assert fake.sleeps == 1


def test_ci_head_not_pushed():
    fake = Fake(view=[_view(OTHER)], remote=OTHER)
    with pytest.raises(Exception, match=f"{OTHER}.*{HEAD}|{HEAD}.*{OTHER}"):
        fake.ci()
    assert fake.sleeps == 0


def test_ci_transient_error_retried():
    fake = Fake(
        [_result(rc=1, stderr="502"), _checks(("build", "pass"), ("lint", "pass"))]
    )
    assert fake.ci() == "passed"


def test_ci_repeated_errors_raise():
    fake = Fake([_result(rc=1, stderr="502")])
    with pytest.raises(RuntimeError, match="502"):
        fake.ci()
    assert fake.sleeps == 2


@pytest.mark.parametrize("call", ["rules", "classic"])
def test_ci_config_error_is_not_none(call):
    answers = {"rules": _result(), "classic": _result()}
    answers[call] = _result(rc=1, stderr="boom")
    with pytest.raises(RuntimeError, match="boom"):
        Fake(**answers).ci()


@pytest.mark.parametrize("contexts", ["", REQUIRED_RULES])
def test_ci_required_workflows_are_unsupported(contexts):
    rules = _result(f"{contexts}::workflow .github/workflows/ci.yml\n")
    with pytest.raises(ValueError, match="ci.yml"):
        Fake(rules=rules).ci()


def test_merge_state_git_failure_raises():
    def shell(argv):
        if argv[0] == "gh":
            return _view()
        return _result(rc=128 if "merge-base" in argv else 0, stderr="bad object")

    with pytest.raises(RuntimeError, match="bad object"):
        pr_gate.merge_state("o/r", "b", shell)


def test_ci_duplicate_name(capsys):
    fake = Fake(
        [_checks(("build", "pass"), ("build", "pending"), rc=8)],
        rules=_result("build\n"),
    )
    assert fake.ci() == "inconclusive"
    assert "build" in capsys.readouterr().err


def _ready(
    ci="passed",
    merge="up-to-date",
    open_=0,
    views=None,
    status="",
    findings=None,
    web=False,
):
    calls = []
    views = list(views or [_view()])

    def shell(argv):
        calls.append(argv)
        if argv[:3] == ["gh", "pr", "view"]:
            return views.pop(0) if len(views) > 1 else views[0]
        if argv[:2] == ["git", "rev-parse"]:
            return _result(HEAD + "\n")
        return _result(status if argv[:2] == ["git", "status"] else "")

    word = pr_gate.ready(
        "o/r", "b", ci, merge, open_, shell, lambda _: None, findings, web
    )
    return word, ["gh", "pr", "ready", "b", "--repo", "o/r"] in calls


@pytest.mark.parametrize("ci", ["passed", "none"])
def test_ready_marks_pr_ready(ci):
    assert _ready(ci=ci) == ("ready", True)


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"ci": "failed"}, "CI is failed"),
        ({"ci": "inconclusive"}, "CI is inconclusive"),
        ({"ci": "unavailable"}, "CI is unavailable"),
        ({"merge": "stale"}, "merge state is stale"),
        ({"open_": 2}, "criteria not met: 2"),
        ({"open_": None}, "acceptance result is unavailable"),
        ({"findings": 2}, "loop review findings open: 2"),
        ({"web": True}, "web check failed"),
        ({"status": " M a.py\n"}, "working tree is not clean"),
        ({"status": "?? log\n"}, "working tree is not clean"),
        ({"views": [_view(OTHER)]}, "local HEAD is not the PR head"),
    ],
)
def test_ready_keeps_draft(kwargs, reason):
    assert _ready(**kwargs) == (f"not ready: {reason}", False)


def test_ready_lists_every_reason():
    word, _ = _ready(ci="failed", merge="stale", open_=1)
    assert word == (
        "not ready: criteria not met: 1; CI is failed; merge state is stale"
    )


def test_ready_waits_for_pr_head():
    assert _ready(views=[_view(OTHER), _view()]) == ("ready", True)


def test_ci_skipped_check_on_draft_is_inconclusive(capsys):
    view = {"baseRefName": "main", "headRefOid": HEAD, "isDraft": True}
    checks = _checks(("build", "pass"), ("lint", "skipping"))
    fake = Fake([checks], view=[_result(json.dumps(view))])
    assert fake.ci() == "inconclusive"
    assert fake.sleeps == 0
    assert "lint" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["ci", "merge-state", "ready"])
def test_main_error_is_unavailable(command, monkeypatch, capsys):
    monkeypatch.setattr(pr_gate, "_shell", lambda argv: _result(rc=1, stderr="boom"))
    assert pr_gate.main([command, "--repo", "o/r", "--branch", "b"]) == 1
    out, err = capsys.readouterr()
    assert out == "unavailable\n"
    assert "boom" in err


def _git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "commit.gpgsign=false", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _commit_and_push(clone, branch, message):
    _git(clone, "commit", "-q", "--allow-empty", "-m", message)
    _git(clone, "push", "-q", "origin", branch)


@pytest.fixture
def clone(tmp_path, monkeypatch):
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "t")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@example.com")
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", "origin")
    _git(tmp_path, "clone", "-q", "origin", "work")
    work = tmp_path / "work"
    _git(work, "checkout", "-q", "-B", "main")
    _commit_and_push(work, "main", "base")
    _git(work, "checkout", "-q", "-b", "b")
    _commit_and_push(work, "b", "feature")
    monkeypatch.chdir(work)
    return work


def _real_git(argv):
    return _view() if argv[0] == "gh" else pr_gate._shell(argv)


def test_merge_state_up_to_date(clone):
    assert pr_gate.merge_state("o/r", "b", _real_git) == "up-to-date"


def test_merge_state_stale(clone, tmp_path):
    _git(tmp_path, "clone", "-q", "origin", "other")
    _commit_and_push(tmp_path / "other", "main", "moved")
    before = _git(clone, "rev-parse", "origin/main")
    assert pr_gate.merge_state("o/r", "b", _real_git) == "stale"
    assert _git(clone, "rev-parse", "origin/main") == before
