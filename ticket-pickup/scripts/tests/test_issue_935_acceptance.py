import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pickup_runner
import pytest


def _shell(argv: list[str], **_: Any) -> Any:
    out = "o/r\n" if argv[0] == "gh" else "abc\n"
    return SimpleNamespace(returncode=0, stdout=out, stderr="")


def _record(run_dir: Path, **fields: Any) -> Path:
    base = {
        "ticket": 625,
        "github_repo": "o/r",
        "pr_base": "origin/main",
        "phase_state": {},
    }
    (run_dir / "run.json").write_text(json.dumps({**base, **fields}))
    return run_dir


@pytest.mark.parametrize(
    ("ticket", "epic", "source"),
    [(625, 7, None), ("PROJ-123", "PROJ-1", "jira")],
)
def test_ac1_new_run_records_source(
    tmp_path: Path, ticket: int | str, epic: int | str, source: str | None
) -> None:
    extra: dict[str, Any] = {} if source is None else {"source": source}
    run_id = pickup_runner.new_run(
        ticket, epic=epic, run_shell=_shell, cwd=tmp_path, **extra
    )
    run_dir = tmp_path / ".context" / "runs" / run_id
    data = json.loads((run_dir / "run.json").read_text())
    assert (data["ticket"], data["epic"]) == (ticket, epic)
    assert data.get("ticket_source", "github") == (source or "github")


@pytest.mark.parametrize(
    ("fields", "source"),
    [
        ({}, "github"),
        ({"ticket_source": "github"}, "github"),
        ({"ticket_source": "jira", "ticket": "PROJ-123"}, "jira"),
    ],
)
def test_ac2_load_inputs_source(
    tmp_path: Path, fields: dict[str, Any], source: str
) -> None:
    run_dir = _record(tmp_path, **fields)
    assert pickup_runner.load_inputs(run_dir, _shell)["source"] == source


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"ticket": "PROJ-123"}, "ticket"),
        ({"ticket_source": "jira", "ticket": 625}, "ticket"),
        ({"ticket_source": "jira", "ticket": "proj-123"}, "ticket"),
        ({"ticket_source": "jira", "ticket": "PROJ-123", "epic": 7}, "epic"),
        ({"ticket_source": "gitlab"}, "ticket_source"),
    ],
)
def test_ac3_ac4_load_inputs_halts(
    tmp_path: Path, fields: dict[str, Any], reason: str
) -> None:
    run_dir = _record(tmp_path, **fields)
    with pytest.raises(pickup_runner.Halt) as exc:
        pickup_runner.load_inputs(run_dir, _shell)
    assert exc.value.reason == f"invalid-inputs:{reason}"


@pytest.mark.parametrize(
    ("ticket", "epic", "source", "reason"),
    [
        ("PROJ-123", None, "github", "ticket"),
        (625, None, "jira", "ticket"),
        (625, "PROJ-1", "github", "epic"),
        ("PROJ-123", 7, "jira", "epic"),
    ],
)
def test_ac3_new_run_halts(
    tmp_path: Path,
    ticket: int | str,
    epic: int | str | None,
    source: str,
    reason: str,
) -> None:
    with pytest.raises(pickup_runner.Halt) as exc:
        pickup_runner.new_run(
            ticket, epic=epic, source=source, run_shell=_shell, cwd=tmp_path
        )
    assert exc.value.reason == f"invalid-inputs:{reason}"


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["--ticket", "625", "--epic", "7"], (625, 7, "github")),
        (
            ["--ticket", "proj-123", "--epic", "proj-1", "--source", "jira"],
            ("PROJ-123", "PROJ-1", "jira"),
        ),
    ],
)
def test_ac5_ac6_main_passes_parsed_ids(
    monkeypatch: pytest.MonkeyPatch,
    args: list[str],
    expected: tuple[int | str, int | str, str],
) -> None:
    seen: dict[str, Any] = {}

    def fake_new_run(ticket: int | str, **kw: Any) -> str:
        seen.update(kw, ticket=ticket)
        return "rid"

    monkeypatch.setattr(pickup_runner, "new_run", fake_new_run)
    monkeypatch.setattr(pickup_runner, "run", lambda *_, **__: ({}, 0))
    monkeypatch.setattr(pickup_runner, "_exit_on_signals", lambda: None)
    assert pickup_runner.main(["run", "--new", *args]) == 0
    assert (seen["ticket"], seen["epic"], seen["source"]) == expected
    assert "source" not in pickup_runner.FLAGS


@pytest.mark.parametrize(
    ("args", "text"),
    [
        (["--ticket", "PROJ-123"], "--source jira"),
        (["--ticket", "625", "--epic", "PROJ-1"], "--source jira"),
        (["--ticket", "625", "--source", "jira"], "invalid Jira key"),
    ],
)
def test_ac6_main_rejects_bad_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    args: list[str],
    text: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    assert pickup_runner.main(["run", "--new", *args]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "failed"
    assert text in out["error"]
    assert not (tmp_path / ".context").exists()


@pytest.mark.parametrize(
    "args",
    [["--new"], ["--new", "--ticket", "625", "--source", "gitlab"]],
)
def test_ac7_other_argument_errors(
    capsys: pytest.CaptureFixture[str], args: list[str]
) -> None:
    assert pickup_runner.main(["run", *args]) == 2
    assert json.loads(capsys.readouterr().out)["error"] == "invalid arguments"
