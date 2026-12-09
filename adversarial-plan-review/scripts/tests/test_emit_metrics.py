import io
import json
from pathlib import Path
from typing import Any

import pytest
from emit_metrics import main

KEYS = [
    "plan_path",
    "reviewers_configured",
    "skipped_reviewers",
    "triage_findings",
    "agent_dispatches",
    "issue_counts",
    "verdicts",
    "verdict_detail",
    "unsupported_rejections",
    "gate",
    "models_resolved",
    "config_warnings",
    "models_resolution_source",
]
RUN = {
    "run_id": "R1",
    "mode": "apply",
    "plan_path": ".context/p.md",
    "reviewers": ["risk"],
    "models_resolved": {"risk": "sonnet"},
}


def _session(outcome: str, **extra: Any) -> dict[str, Any]:
    return {
        "outcome": outcome,
        "agent_dispatches": 3,
        "triage_findings": 1,
        "skipped_reviewers": [],
        "gate": None,
        "config_warnings": [],
        "models_resolution_source": "default",
        **extra,
    }


def _emit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    session: dict[str, Any],
    files: dict[str, Any] | None = None,
    run: dict[str, Any] | None = RUN,
) -> int:
    state = tmp_path / "state"
    state.mkdir(exist_ok=True)
    for name, data in {"run.json": run, **(files or {})}.items():
        if data is not None:
            (state / name).write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(session)))
    return main(["--root", str(tmp_path), "--state-dir", "state"])


def _detail(tmp_path: Path) -> dict[str, Any]:
    log = tmp_path / "adversarial-plan-review-log" / "R1.json"
    return json.loads(log.read_text(encoding="utf-8"))["detail"]


def _verdicts(*kinds: Any) -> dict[str, Any]:
    return {
        "verdicts": [{"issue_id": f"I{i}", "verdict": k} for i, k in enumerate(kinds)]
    }


def _ledger(*severities: str) -> list[dict[str, str]]:
    return [{"id": f"I{i}", "severity": s} for i, s in enumerate(severities)]


def test_revised_detail_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    validation = {"verdict_detail": [{"issue_id": "I1"}], "unsupported_rejections": 1}
    files = {
        "ledger.json": _ledger("high", "low"),
        "verdicts-round-1.json": _verdicts("accepted", "rejected"),
        "validation.json": validation,
    }
    assert _emit(tmp_path, monkeypatch, _session("revised"), files) == 0
    detail = _detail(tmp_path)
    assert list(detail) == KEYS
    assert detail["verdicts"] == {
        "accepted": 1,
        "modified": 0,
        "rejected": 1,
        "deferred": 0,
    }
    assert detail["verdict_detail"] == validation["verdict_detail"]
    assert detail["unsupported_rejections"] == 1
    out = json.loads(capsys.readouterr().out)
    assert out["path"].endswith("adversarial-plan-review-log/R1.json")


def test_revised_without_validation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    files = {
        "ledger.json": _ledger("low"),
        "verdicts-round-1.json": _verdicts("accepted"),
        "verdicts-for-validation.json": _verdicts("deferred"),
    }
    assert _emit(tmp_path, monkeypatch, _session("revised"), files) == 0
    detail = _detail(tmp_path)
    assert detail["verdict_detail"] == []
    assert detail["unsupported_rejections"] is None
    assert detail["verdicts"]["deferred"] == 1
    assert detail["verdicts"]["accepted"] == 0


def test_integrity_violation_zeroes_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    session = _session(
        "integrity-violation", violated_agent="risk", integrity_reasons=["x"]
    )
    assert _emit(tmp_path, monkeypatch, session, {"ledger.json": _ledger("high")}) == 0
    detail = _detail(tmp_path)
    assert detail["issue_counts"]["total"] == 0
    assert detail["verdicts"] is None
    assert detail["verdict_detail"] == []
    assert detail["unsupported_rejections"] == 0
    assert detail["violated_agent"] == "risk"
    assert detail["integrity_reasons"] == ["x"]


def test_dry_run_counts_from_ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    run = {**RUN, "mode": "dry-run"}
    files = {"ledger.json": _ledger("high", "low", "low")}
    assert _emit(tmp_path, monkeypatch, _session("dry-run"), files, run) == 0
    rec = json.loads(
        (tmp_path / "adversarial-plan-review-log" / "R1.json").read_text("utf-8")
    )
    assert rec["mode"] == "dry-run"
    assert rec["detail"]["issue_counts"] == {
        "total": 3,
        "by_severity": {"critical": 0, "high": 1, "medium": 0, "low": 2, "info": 0},
    }
    assert rec["detail"]["verdicts"] is None


@pytest.mark.parametrize("validation", [[], {"verdict_detail": [1]}])
def test_revised_edge_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, validation: Any
):
    files: dict[str, Any] = {"ledger.json": []}
    assert _emit(tmp_path, monkeypatch, _session("revised"), files) == 0
    assert set(_detail(tmp_path)["verdicts"].values()) == {0}
    (tmp_path / "adversarial-plan-review-log" / "R1.json").unlink()
    files = {
        "ledger.json": [],
        "verdicts-round-1.json": _verdicts("accepted", "bogus", "str"),
        "validation.json": validation,
    }
    files["verdicts-round-1.json"]["verdicts"].append("not a dict")
    assert _emit(tmp_path, monkeypatch, _session("revised"), files) == 0
    detail = _detail(tmp_path)
    assert detail["verdicts"] == {
        "accepted": 1,
        "modified": 0,
        "rejected": 0,
        "deferred": 0,
    }
    assert detail["verdict_detail"] == []
    assert detail["unsupported_rejections"] is None


def test_unknown_outcome_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    assert _emit(tmp_path, monkeypatch, _session("bogus")) != 0
    assert not (tmp_path / "adversarial-plan-review-log").exists()


def test_missing_inputs_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    assert _emit(tmp_path, monkeypatch, _session("no-findings"), run=None) != 0
    session = _session("no-findings")
    del session["gate"]
    assert _emit(tmp_path, monkeypatch, session) != 0
    assert "gate" in capsys.readouterr().err
    for outcome in ("dry-run", "revised"):
        assert _emit(tmp_path, monkeypatch, _session(outcome)) != 0
    assert not (tmp_path / "adversarial-plan-review-log").exists()
    files: dict[str, Any] = {"ledger.json": []}
    assert _emit(tmp_path, monkeypatch, _session("revised"), files) == 0
    capsys.readouterr()
    assert _emit(tmp_path, monkeypatch, _session("revised"), files) != 0
    assert "already exists" in capsys.readouterr().err
    bad: dict[str, Any] = {"ledger.json": {"severity": "urgent"}}
    assert _emit(tmp_path, monkeypatch, _session("dry-run"), bad) != 0


def test_plan_path_repo_relative(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    plan = tmp_path / ".context" / "implementation-plan.md"
    run = {**RUN, "plan_path": str(plan)}
    assert _emit(tmp_path, monkeypatch, _session("no-findings"), run=run) == 0
    assert _detail(tmp_path)["plan_path"] == ".context/implementation-plan.md"
    on_disk = json.loads((tmp_path / "state" / "run.json").read_text("utf-8"))
    assert on_disk["plan_path"] == str(plan)


def test_plan_path_outside_repo_is_basename(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "elsewhere" / "plan.md"
    run = {**RUN, "plan_path": str(outside)}
    assert _emit(root, monkeypatch, _session("no-findings"), run=run) == 0
    assert _detail(root)["plan_path"] == "plan.md"


def test_non_list_verdict_detail_is_absent_with_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    files: dict[str, Any] = {
        "ledger.json": [],
        "validation.json": {"verdict_detail": {"a": 1}, "unsupported_rejections": 2},
    }
    assert _emit(tmp_path, monkeypatch, _session("revised"), files) == 0
    detail = _detail(tmp_path)
    assert detail["verdict_detail"] == []
    assert detail["unsupported_rejections"] is None
    assert "verdict_detail" in json.loads(capsys.readouterr().out)["warnings"][0]


def test_unknown_severity_and_verdict_warn_and_skip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    files = {
        "ledger.json": _ledger("high", "urgent"),
        "verdicts-round-1.json": _verdicts("accepted", "bogus"),
    }
    assert _emit(tmp_path, monkeypatch, _session("revised"), files) == 0
    detail = _detail(tmp_path)
    assert detail["issue_counts"]["total"] == 1
    assert detail["issue_counts"]["by_severity"]["high"] == 1
    assert detail["verdicts"]["accepted"] == 1
    warnings = json.loads(capsys.readouterr().out)["warnings"]
    assert len(warnings) == 2
    assert all(w.startswith("unknown:") for w in warnings)
