from types import SimpleNamespace

import pickup_runner

LOGS = ["adversarial-review-log/a.json", "adversarial-plan-review-log/b.json"]


def _run(monkeypatch, tmp_path, untracked, fail=None):
    calls = []
    notes = []

    def run_shell(argv):
        calls.append(argv)
        out = "\0".join(untracked) + "\0" if "ls-files" in argv else ""
        rc = 1 if fail and fail in argv else 0
        return SimpleNamespace(returncode=rc, stdout=out, stderr="")

    monkeypatch.setattr(pickup_runner, "_note", lambda c, k, v: notes.append(k))
    ctx = SimpleNamespace(cwd=tmp_path, run_dir=tmp_path, run_shell=run_shell)
    pickup_runner._commit_review_logs(ctx)
    return calls, notes


def _subs(calls):
    return [next(a for a in c[1:] if not a.startswith("-")) for c in calls]


def test_ac1_untracked_review_logs_are_committed_and_pushed(monkeypatch, tmp_path):
    calls, notes = _run(monkeypatch, tmp_path, LOGS)

    assert _subs(calls) == ["ls-files", "add", "commit", "push"]
    assert notes == []
    for path in LOGS:
        assert path in calls[1]


def test_ac1_nothing_untracked_makes_no_commit(monkeypatch, tmp_path):
    calls, notes = _run(monkeypatch, tmp_path, [])

    assert _subs(calls) == ["ls-files"]
    assert notes == []


def test_ac1_failed_push_is_rolled_back_with_warning(monkeypatch, tmp_path):
    calls, notes = _run(monkeypatch, tmp_path, LOGS, fail="push")

    assert _subs(calls)[-1] == "reset"
    assert notes == ["warning"]
