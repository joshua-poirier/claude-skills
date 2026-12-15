"""Acceptance tests for #811 (implement ancestry check against base_sha)."""

import json
from types import SimpleNamespace

import pickup_runner

BRANCH = "811-x"
URL = "https://github.com/o/r/pull/1"
SHA = "b" * 40


def make_ctx(tmp_path, monkeypatch, record, ancestor=False):
    (tmp_path / "runner").mkdir()
    (tmp_path / "runner" / "implement.json").write_text(
        json.dumps({"branch": BRANCH, "pr_url": URL})
    )
    monkeypatch.setattr(pickup_runner, "_read", lambda run_dir: record)
    calls = []

    def run_shell(argv, timeout=None):
        calls.append(argv)
        if argv[:3] == ["gh", "pr", "view"]:
            pr = {"url": URL, "headRefName": BRANCH, "state": "OPEN"}
            return SimpleNamespace(returncode=0, stdout=json.dumps(pr))
        if "--is-ancestor" in argv:
            return SimpleNamespace(returncode=0 if ancestor else 1, stdout="")
        return SimpleNamespace(returncode=0, stdout=BRANCH + "\n")

    ctx = SimpleNamespace(
        run_dir=tmp_path,
        inputs={"pr_base": "origin/main", "github_repo": "o/r"},
        run_shell=run_shell,
    )
    return ctx, calls


def ancestry(calls):
    return [c for c in calls if "--is-ancestor" in c]


def test_ac1_ancestry_uses_recorded_base_sha(tmp_path, monkeypatch):
    ctx, calls = make_ctx(tmp_path, monkeypatch, {"base_sha": SHA}, ancestor=True)
    assert pickup_runner._implement_problem(ctx) is None
    assert ancestry(calls) == [["git", "merge-base", "--is-ancestor", SHA, "HEAD"]]


def test_ac1_ancestry_falls_back_to_pr_base(tmp_path, monkeypatch):
    ctx, calls = make_ctx(tmp_path, monkeypatch, {}, ancestor=True)
    assert pickup_runner._implement_problem(ctx) is None
    assert ancestry(calls)[0][3] == "origin/main"


def test_ac2_stale_base_hint_names_update_phase(tmp_path, monkeypatch):
    ctx, _ = make_ctx(tmp_path, monkeypatch, {"base_sha": SHA})
    hint = pickup_runner._implement_problem(ctx)
    assert hint is not None
    assert "update-phase" in hint
    assert "--phase phase3 --status started" in hint
    assert "run_state.py" in hint
