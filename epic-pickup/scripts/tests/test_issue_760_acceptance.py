import json
import os
from pathlib import Path

import epic_runner
import epic_state
import pytest

CTX = ".context/epic-pickup"
LOCK = Path(CTX) / "epic-621.lock"
DEAD_PID = 999_999_999
DONE = {"status": "done", "completed": [631], "total": 1}
HALTED = {
    "status": "halted",
    "reason": "node-halted:permission-denied:plan",
    "remaining": [631],
}


@pytest.fixture(autouse=True)
def _cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    epic_state.init(CTX, 621, [631])


def hold_lock(pid=None):
    LOCK.mkdir(parents=True, exist_ok=True)
    (LOCK / "info").write_text(f"pid={pid or os.getpid()}\nstarted=x\n")


def drop_lock():
    (LOCK / "info").unlink()
    LOCK.rmdir()


def write_result(result):
    (Path(CTX) / "epic-621.result.json").write_text(json.dumps(result))


def watch(*changes):
    pending = list(changes)

    def sleep(_seconds):
        if not pending:
            pytest.fail("watch kept polling")
        pending.pop(0)()

    deps = epic_runner.Deps(skill_glob=str(Path.cwd() / "none/SKILL.md"))
    return epic_runner.watch(621, deps=deps, sleep=sleep)


def finish_done():
    write_result(DONE)
    drop_lock()


@pytest.mark.parametrize(
    "pid, change, code, expected",
    [
        (None, finish_done, 0, "run ended: done"),
        (
            None,
            lambda: (write_result(HALTED), drop_lock()),
            1,
            "run ended: halted",
        ),
        (DEAD_PID, None, 1, "killed or crashed"),
        (None, drop_lock, 1, "lock lost"),
    ],
    ids=["done", "halted", "runner-killed", "lock-lost"],
)
def test_every_terminal_state_prints_a_line(capsys, pid, change, code, expected):
    """`watch` prints at least one line for every terminal state (done, halted,
    runner killed, lock lost). A crash is never silent."""
    hold_lock(pid)
    assert watch(*([change] if change else [])) == code
    assert expected in capsys.readouterr().out


def test_silent_when_unchanged_and_tolerates_bad_node_log(capsys):
    """`watch` prints nothing while nothing changes, and does not fail on a
    missing or half-written node log."""
    hold_lock()
    (Path(CTX) / "baseline-631").write_text("")
    run = Path(".context/runs/20261210T000000Z-ticket-631-1")
    run.mkdir(parents=True)
    log = run / "run.json"
    seen = []

    def then(change):
        def apply():
            seen.append(capsys.readouterr().out)
            change()

        return apply

    code = watch(
        then(lambda: None),
        then(lambda: log.write_text('{"runner": {"st')),
        then(lambda: None),
        then(finish_done),
    )
    assert code == 0
    assert seen[0]
    assert seen[1:] == ["", "", ""]


def test_halt_line_names_reason_and_resume_command(capsys):
    """A halt line names the reason and the resume command (uses #759)."""
    write_result(HALTED)
    assert watch() == 1
    (line,) = [x for x in capsys.readouterr().out.splitlines() if "halted" in x]
    assert HALTED["reason"] in line
    assert "Resume: " in line
    assert "epic_runner.py start --plan-file" in line
    assert "epic-621.plan.json" in line
