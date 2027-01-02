import json
from types import SimpleNamespace
from typing import Any, cast

import pickup_runner
import pr_gate
import pytest
import summary

HEAD = "a" * 40


def _result(stdout="", rc=0, stderr=""):
    return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=rc)


def _shell(required="build\n", bucket="pass", ancestor_rc=0):
    view = json.dumps({"baseRefName": "main", "headRefOid": HEAD})
    checks = json.dumps([{"name": "build", "bucket": bucket}])

    def run(argv):
        if argv[:3] == ["gh", "pr", "view"]:
            return _result(view)
        if argv[:3] == ["gh", "pr", "checks"]:
            return _result(checks)
        if argv[:3] == ["gh", "api", "--paginate"]:
            return _result(required)
        if argv[:2] == ["git", "rev-parse"]:
            return _result(HEAD)
        if argv[:2] == ["git", "merge-base"]:
            return _result(rc=ancestor_rc)
        return _result()

    return run


@pytest.mark.parametrize(
    ("required", "bucket", "word"),
    [
        ("build\n", "pass", "passed"),
        ("build\n", "fail", "failed"),
        ("", "pass", "none"),
        ("build\n", "pending", "inconclusive"),
    ],
)
def test_c1_ci_word(required, bucket, word):
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds

    shell = _shell(required, bucket)
    assert pr_gate.ci("o/r", "b", shell, sleep, lambda: now[0]) == word


@pytest.mark.parametrize(("rc", "word"), [(1, "stale"), (0, "up-to-date")])
def test_c2_merge_state_word(rc, word):
    assert pr_gate.merge_state("o/r", "b", _shell(ancestor_rc=rc)) == word


def test_c3_summary_prints_both_lines():
    record = {"notes": {"ci": "failed", "merge_state": "stale"}}
    lines = summary.render(record, None, 7, None, False).splitlines()
    assert "CI: failed" in lines
    assert "Merge state: stale" in lines


@pytest.mark.parametrize("command", ["ci", "merge-state"])
def test_c3_gate_error_prints_unavailable(command, monkeypatch, capsys):
    monkeypatch.setattr(pr_gate, "_shell", lambda argv: _result(rc=1, stderr="x"))
    pr_gate.main([command, "--repo", "o/r", "--branch", "b"])
    assert capsys.readouterr().out == "unavailable\n"


@pytest.mark.parametrize("command", ["ci", "merge-state"])
def test_c3_runner_survives_gate_error(command, monkeypatch):
    def run_shell(argv, timeout=None):
        if argv[0] == "git":
            return _result("b\n")
        raise OSError("x")

    monkeypatch.setattr(pickup_runner, "_note", lambda *args: None)
    ctx: Any = SimpleNamespace(
        run_shell=run_shell, inputs={"github_repo": "o/r"}, caps={"pr_gate": 1}
    )
    ctx = cast(pickup_runner.Ctx, ctx)
    assert pickup_runner._pr_gate(ctx, command) == "unavailable"
