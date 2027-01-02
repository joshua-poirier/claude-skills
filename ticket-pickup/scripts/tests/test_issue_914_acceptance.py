import json
from types import SimpleNamespace
from typing import Any, cast

import pickup_runner
import pr_gate
import pytest
import summary

HEAD = "a" * 40
MARK_READY = ["gh", "pr", "ready", "b", "--repo", "o/r"]


def _result(stdout: str = "", rc: int = 0, stderr: str = "") -> SimpleNamespace:
    return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=rc)


def _ready(
    ci: str = "passed", merge: str = "up-to-date", open_criteria: int = 0
) -> tuple[str, bool]:
    calls: list[list[str]] = []

    def shell(argv: list[str]) -> SimpleNamespace:
        calls.append(argv)
        if argv[:3] == ["gh", "pr", "view"]:
            return _result(json.dumps({"headRefOid": HEAD}))
        if argv[:2] == ["git", "rev-parse"]:
            return _result(HEAD)
        return _result()

    word = pr_gate.ready("o/r", "b", ci, merge, open_criteria, shell, lambda _: None)
    return word, MARK_READY in calls


def _draft(
    monkeypatch: pytest.MonkeyPatch, undo: SimpleNamespace
) -> tuple[list[list[str]], list[str]]:
    calls: list[list[str]] = []
    warnings: list[str] = []

    def shell(argv: list[str], timeout: float | None = None) -> SimpleNamespace:
        calls.append(argv)
        if argv[0] == "git":
            return _result("b\n")
        if argv[:3] == ["gh", "pr", "view"]:
            return _result(json.dumps({"state": "OPEN", "isDraft": False}))
        return undo

    monkeypatch.setattr(
        pickup_runner, "_note", lambda ctx, key, text: warnings.append(text)
    )
    ctx: Any = SimpleNamespace(run_shell=shell, inputs={"github_repo": "o/r"})
    pickup_runner._ensure_draft(cast(pickup_runner.Ctx, ctx))
    return calls, warnings


def test_c1_pr_is_created_and_kept_as_draft(monkeypatch):
    doc = (pickup_runner.PHASE_DIR / "phase-3.md").read_text()
    assert "gh pr create --draft" in doc
    calls, _ = _draft(monkeypatch, _result())
    assert [*MARK_READY, "--undo"] in calls


@pytest.mark.parametrize("ci", ["passed", "none"])
def test_c2_all_conditions_met_marks_ready(ci):
    assert _ready(ci=ci) == ("ready", True)


@pytest.mark.parametrize(
    ("ci", "merge", "open_criteria", "reason"),
    [
        ("failed", "up-to-date", 0, "CI is failed"),
        ("inconclusive", "up-to-date", 0, "CI is inconclusive"),
        ("passed", "stale", 0, "merge state is stale"),
        ("passed", "up-to-date", 1, "criteria not met: 1"),
    ],
)
def test_c3_stays_draft_with_reason(ci, merge, open_criteria, reason):
    assert _ready(ci, merge, open_criteria) == (f"not ready: {reason}", False)


def test_c3_summary_names_every_reason():
    word, marked = _ready("failed", "stale", 1)
    assert not marked
    record = {"notes": {"pr_ready": word}}
    lines = summary.render(record, None, 7, None, False).splitlines()
    assert (
        "PR: not ready: criteria not met: 1; CI is failed; merge state is stale"
        in lines
    )


def test_c4_no_draft_support_only_warns(monkeypatch):
    _, warnings = _draft(monkeypatch, _result(rc=1, stderr="no drafts"))
    assert warnings == ["could not convert the PR to a draft: no drafts"]
