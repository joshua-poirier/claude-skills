import json
import pathlib
import subprocess
import sys

import pytest

SCRIPT = pathlib.Path(__file__).parent.parent / "emit_metrics.py"
RUN_ID = "20260101T000000"
STATUSES = ("accepted", "modified", "rejected", "deferred", "resolved", "withdrawn")


def _write(cwd, name, value):
    state = cwd / ".adversarial-review"
    state.mkdir(exist_ok=True)
    text = value if isinstance(value, str) else json.dumps(value)
    (state / name).write_text(text)


def _setup(cwd, session, mode="apply", ledger=None):
    _write(
        cwd,
        "run.json",
        {
            "run_id": RUN_ID,
            "mode": mode,
            "base_ref": "main",
            "head_sha": "a1",
            "current_round": 1,
            "max_rounds": 5,
            "reviewers": ["generalist", "security"],
            "post_implementation_review": True,
        },
    )
    if session is not None:
        _write(cwd, "session.json", session)
    if ledger is not None:
        _write(cwd, "ledger.json", ledger)


def _run(cwd):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(cwd / "root")],
        cwd=cwd,
        capture_output=True,
        text=True,
    )


def _dest(cwd):
    return cwd / "root" / "adversarial-review-log"


def _record(cwd):
    return json.loads((_dest(cwd) / f"{RUN_ID}.json").read_text())


def test_writes_converged_record(tmp_path):
    session = {
        "outcome": "converged-clean",
        "rounds_run": 1,
        "publish_status": "skipped:no-open-pr",
    }
    _setup(tmp_path, session, ledger=[{"status": "open"}, {"status": "resolved"}])

    result = _run(tmp_path)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["path"] == str(_dest(tmp_path) / f"{RUN_ID}.json")
    record = _record(tmp_path)
    detail = record["detail"]
    assert record["outcome"] == "converged-clean"
    assert (detail["base_ref"], detail["head_sha"]) == ("main", "a1")
    assert detail["rounds_run"] == 1
    assert detail["publish_status"] == "skipped:no-open-pr"
    assert detail["issue_counts"] == {
        "total": 2,
        "open": 1,
        "by_status": {s: int(s == "resolved") for s in STATUSES},
    }
    assert detail["reviewers_configured"] == ["generalist", "security"]


def test_missing_ledger_gives_zero_counts(tmp_path):
    _setup(tmp_path, {"outcome": "incomplete"})

    result = _run(tmp_path)

    assert result.returncode == 0, result.stderr
    assert _record(tmp_path)["detail"]["issue_counts"]["total"] == 0


def test_converged_without_ledger_rejected(tmp_path):
    _setup(tmp_path, {"outcome": "converged-clean"})

    result = _run(tmp_path)

    assert result.returncode == 2
    assert not _dest(tmp_path).exists()


def test_dry_run_mode_from_run_json(tmp_path):
    _setup(tmp_path, {"outcome": "dry-run"}, mode="dry-run", ledger=[])

    result = _run(tmp_path)

    assert result.returncode == 0, result.stderr
    assert _record(tmp_path)["mode"] == "dry-run"


def test_invalid_outcome_rejected(tmp_path):
    _setup(tmp_path, {"outcome": "done"}, ledger=[])

    result = _run(tmp_path)

    assert result.returncode == 2
    assert result.stderr.startswith("emit_metrics:")
    assert not _dest(tmp_path).exists()


def test_session_fields_override_defaults(tmp_path):
    _setup(tmp_path, {"outcome": "cap-hit", "rounds_run": 3}, ledger=[])

    assert _run(tmp_path).returncode == 0
    assert _record(tmp_path)["detail"]["rounds_run"] == 3


def test_protected_fields_not_overridden(tmp_path):
    session = {
        "outcome": "cap-hit",
        "issue_counts": {"total": 99},
        "head_sha": "zzz",
        "max_rounds": 99,
        "reviewers_configured": ["x"],
    }
    _setup(tmp_path, session, ledger=[])

    result = _run(tmp_path)

    detail = _record(tmp_path)["detail"]
    assert detail["issue_counts"]["total"] == 0
    assert detail["head_sha"] == "a1"
    assert detail["max_rounds"] == 5
    assert detail["reviewers_configured"] == ["generalist", "security"]
    assert "head_sha" in json.loads(result.stdout)["warnings"][0]


@pytest.mark.parametrize("session", [None, "{not json", {"rounds_run": 1}])
def test_bad_session_rejected(tmp_path, session):
    _setup(tmp_path, session, ledger=[])

    result = _run(tmp_path)

    assert result.returncode == 2
    assert not _dest(tmp_path).exists()


def test_repeat_call_rejected(tmp_path):
    _setup(tmp_path, {"outcome": "cap-hit"}, ledger=[])
    assert _run(tmp_path).returncode == 0
    first = (_dest(tmp_path) / f"{RUN_ID}.json").read_text()
    _write(tmp_path, "session.json", {"outcome": "incomplete"})

    result = _run(tmp_path)

    assert result.returncode == 2
    assert (_dest(tmp_path) / f"{RUN_ID}.json").read_text() == first


def test_root_defaults_to_cwd(tmp_path):
    _setup(tmp_path, {"outcome": "converged-clean"}, ledger=[])

    result = subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=tmp_path, capture_output=True, text=True
    )

    expected = tmp_path / "adversarial-review-log" / f"{RUN_ID}.json"
    assert result.returncode == 0, result.stderr
    assert expected.exists()
    assert f"adversarial-review-log/{RUN_ID}.json" in result.stdout
