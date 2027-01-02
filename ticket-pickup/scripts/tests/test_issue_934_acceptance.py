import json
from pathlib import Path

import pytest
import run_state
import ticket_read


def _init(run_dir: Path, *args: str) -> int:
    fixed = ["--run-dir", str(run_dir), "--source", "ticket-pickup", "--base-sha", "x"]
    return run_state.main(["init", *fixed, *args])


def _find(context_dir: Path, ticket: str) -> int:
    fixed = ["--context-dir", str(context_dir), "--base-sha", "x"]
    jira = ["--ticket-source", "jira", "--ticket", ticket]
    return run_state.main(["find-resumable", *fixed, *jira])


def _resumable_run(run_dir: Path, context_dir: Path) -> None:
    for name in ("ticket.md", "implementation-plan.md"):
        artifact = context_dir / name
        artifact.write_text(name)
        run_state.record_artifact_hash(str(run_dir), name, str(artifact))
    run_state.update_phase(str(run_dir), "phase5", "failure")


def test_ac1_parse_ticket_normalizes() -> None:
    assert ticket_read.parse_ticket("625", "github") == 625
    assert ticket_read.parse_ticket("proj-123", "jira") == "PROJ-123"


@pytest.mark.parametrize("raw", ["0", "-1", "abc"])
def test_ac1_parse_ticket_rejects_non_positive_github(raw: str) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        ticket_read.parse_ticket(raw, "github")


@pytest.mark.parametrize("flag", ["--source", "--ticket-source"])
def test_ac1_key_shaped_github_input_hints_jira(flag: str) -> None:
    with pytest.raises(ValueError, match=f"pass {flag} jira"):
        ticket_read.parse_ticket("PROJ-123", "github", flag=flag)


def test_ac2_label() -> None:
    assert ticket_read.label(625) == "#625"
    assert ticket_read.label("PROJ-123") == "PROJ-123"


def test_ac4_init_run_omits_default_ticket_source(tmp_path: Path) -> None:
    default = run_state.init_run(str(tmp_path / "a"), "s", 1, None, "x")
    jira = run_state.init_run(
        str(tmp_path / "b"), "s", "AB-1", None, "x", ticket_source="jira"
    )
    assert "ticket_source" not in default
    assert "ticket_source" not in json.loads((tmp_path / "a/run.json").read_text())
    assert jira["ticket_source"] == "jira"
    assert json.loads((tmp_path / "b/run.json").read_text())["ticket_source"] == "jira"


def test_ac5_init_defaults_to_github(tmp_path: Path) -> None:
    assert _init(tmp_path / "run", "--ticket", "429", "--epic", "7") == 0
    data = json.loads((tmp_path / "run/run.json").read_text())
    assert (data["ticket"], data["epic"]) == (429, 7)
    assert "ticket_source" not in data


def test_ac5_jira_init_and_exact_key_resume(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = tmp_path / "runs/r1"
    jira = ["--ticket-source", "jira", "--ticket", "proj-123", "--epic", "proj-1"]
    assert _init(run_dir, *jira) == 0
    data = json.loads((run_dir / "run.json").read_text())
    assert (data["ticket"], data["epic"]) == ("PROJ-123", "PROJ-1")
    assert (data["ticket_source"], data["source"]) == ("jira", "ticket-pickup")
    _resumable_run(run_dir, tmp_path)
    capsys.readouterr()

    assert _find(tmp_path, "proj-123") == 0
    assert json.loads(capsys.readouterr().out)["resumable"] is True
    assert _find(tmp_path, "PROJ-12") == 0
    assert json.loads(capsys.readouterr().out) == {"resumable": False}


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["--ticket", "PROJ-123"], "--ticket-source jira"),
        (["--ticket", "429", "--epic", "PROJ-1"], "--ticket-source jira"),
        (["--ticket", "AB1", "--ticket-source", "jira"], "expected a key like"),
    ],
)
def test_ac6_init_bad_id_warns(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    args: list[str],
    expected: str,
) -> None:
    assert _init(tmp_path / "run", *args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "warning"
    assert expected in out["error"]
    assert not (tmp_path / "run").exists()


def test_ac6_find_resumable_bad_id_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _find(tmp_path, "AB1") == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"
