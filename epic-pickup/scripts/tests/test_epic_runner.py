import contextlib
import fcntl
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import Mock

import epic_runner
import epic_state
import pytest
from epic_runner import Deps

CTX = ".context/epic-pickup"
RUNS = Path(".context/runs")
LOCK = Path(CTX) / "epic-621.lock"
USAGE = ("usage-exhausted", "low-usage")


class Fake:
    def __init__(self, current: str = "", porcelain: str = ""):
        self.preflight = {
            "ok": True,
            "message": "ok",
            "usage_verdict": "ok",
            "remaining": {"five_hour": 80, "seven_day": 50},
            "max_run_minutes": 600,
        }
        self.status = {"state": "done", "usage_verdict": "ok"}
        self.results: dict[int, dict] = {}
        self.phase6 = "success"
        self.run_timed_out = False
        self.current = current
        self.porcelain = porcelain
        self.argvs: list[list[str]] = []
        self.calls: list[list[str]] = []
        self.drift_calls: list[list[str]] = []
        self.sub_issues: dict[int, list[int]] = {}
        self.split_notes: dict[str, str] = {}
        self.blocked: dict[int, list[int]] = {}
        self.api_fails = False
        self.n = 0
        self.prs: dict[str, dict] = {}
        self.view_error: str | None = None
        self.edit_fails = False

    def edits(self) -> list[list[str]]:
        return [c for c in self.calls if c[:3] == ["gh", "pr", "edit"]]

    def launch(self, argv: list[str], timeout_s: float, log_dir: Path) -> dict:
        self.argvs.append(argv)
        cmd = argv[2]
        if cmd == "preflight":
            out = self.preflight
        elif cmd == "status":
            out = self.status
        elif self.run_timed_out:
            return {"code": -9, "stdout": "", "timed_out": True}
        else:
            if "--new" in argv:
                ticket = int(argv[argv.index("--ticket") + 1])
                self.n += 1
                run_dir = RUNS / f"20261209T00000{self.n}Z-ticket-{ticket}-1"
            else:
                run_dir = RUNS / argv[argv.index("--run-id") + 1]
                ticket = int(run_dir.name.split("-")[2])
            out = self.results.get(ticket, {"status": "done"})
            state = "done" if out["status"] == "done" else "halted"
            notes = (
                {"variant": "decomposed-no-handoff", **self.split_notes}
                if ticket in self.sub_issues
                else None
            )
            write_run(run_dir, state, self.phase6, notes)
        return {
            "code": 0,
            "stdout": "noise\n" + json.dumps(out) + "\n\n",
            "timed_out": False,
        }

    def shell(self, cmd: list[str]) -> str:
        self.calls.append(cmd)
        if cmd[:3] == ["git", "status", "--porcelain"]:
            return self.porcelain
        if cmd[:4] == ["gh", "api", "--paginate", "--slurp"]:
            if self.api_fails:
                raise RuntimeError("gh api failed")
            m = re.search(
                r"/issues/(\d+)/(sub_issues|dependencies/blocked_by)$", cmd[4]
            )
            assert m, cmd
            number = m[1]
            if m[2] == "sub_issues":
                subs = self.sub_issues[int(number)]
                item = {"title": "T1 — x", "state": "open"}
                return json.dumps([[{"number": n, **item} for n in subs]])
            return json.dumps(
                [[{"number": n} for n in self.blocked.get(int(number), [])]]
            )
        if cmd[:3] == ["git", "branch", "--show-current"]:
            return self.current + "\n"
        if cmd[:2] == ["git", "checkout"] and "--detach" not in cmd:
            self.current = cmd[-1]
        if cmd[:3] == ["gh", "pr", "view"] and cmd[4:] == ["--json", "state,body"]:
            if self.view_error == "raise":
                raise RuntimeError("gh pr view failed")
            if self.view_error:
                return self.view_error
            return json.dumps({"state": "OPEN", "body": "", **self.prs.get(cmd[3], {})})
        if cmd[:3] == ["gh", "pr", "edit"]:
            if self.edit_fails:
                raise RuntimeError("gh pr edit failed")
            self.prs.setdefault(cmd[3], {})["body"] = cmd[5]
            return ""
        if cmd[:3] == ["gh", "pr", "view"]:
            return f"https://github.com/o/r/pull/{cmd[3].split('-')[0]}\n"
        if cmd[:3] == ["gh", "issue", "develop"] and "--list" in cmd:
            return f"{cmd[3]}-slug\n"
        return ""

    def drift(self, cmd: list[str]) -> tuple[int, str]:
        self.drift_calls.append(cmd)
        return 0, ""

    def subcommands(self) -> list[str]:
        return [a[2] for a in self.argvs]

    def runs(self) -> list[list[str]]:
        return [a for a in self.argvs if a[2] == "run"]

    def pr_viewed(self) -> bool:
        return any(c[:3] == ["gh", "pr", "view"] for c in self.calls)


def write_run(
    run_dir: Path, state: str, phase6: str = "success", notes: dict | None = None
) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    record: dict = {
        "runner": {"state": state},
        "phase_state": {"phase6": phase6},
        "loop_review": {"outcome": "converged"},
    }
    if notes:
        record["notes"] = notes
    (run_dir / "run.json").write_text(json.dumps(record))


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    scripts = tmp_path / "tp/1.0/scripts"
    scripts.mkdir(parents=True)
    (scripts / "pickup_runner.py").write_text("p.add_argument('--new')\n")
    skill = tmp_path / "tp/1.0/skills/ticket-pickup"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("--base <ref>\n")
    write_plan()
    return tmp_path


def write_plan(**fields) -> None:
    plan = {"epic": 621, "repo": "o/r", "order": [631, 632], **fields}
    Path("plan.json").write_text(json.dumps(plan))


def deps(fake: Fake) -> Deps:
    return Deps(
        run_shell=fake.shell,
        drift_run=fake.drift,
        launch=fake.launch,
        skill_glob=str(Path.cwd() / "tp/*/skills/ticket-pickup/SKILL.md"),
    )


def go(fake: Fake) -> tuple[dict, int]:
    return epic_runner.run(
        "plan.json",
        node_timeout=None,
        session_limit=25,
        weekly_limit=5,
        deps=deps(fake),
    )


def init_state(order=(631, 632), completed=()) -> None:
    epic_state.init(CTX, 621, list(order))
    for t in completed:
        epic_state.mark_complete(CTX, 621, t, f"{t}-slug", f"https://x/pull/{t}")


def completed() -> dict:
    return epic_state.load(CTX, 621)["completed"]


def write_baseline(ticket: int, text: str = "") -> Path:
    path = Path(CTX) / f"baseline-{ticket}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_fresh_run_completes_all_nodes(env):
    fake = Fake()
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    assert result["completed"] == [631, 632] and result["total"] == 2
    assert set(completed()) == {"631", "632"}
    assert fake.subcommands() == ["preflight", "run", "status", "run"]
    first, second = fake.runs()
    assert "--new" in first and first[first.index("--base") + 1] == "origin/main"
    assert "--new" in second and second[second.index("--base") + 1] == "631-slug"
    status = fake.argvs[2]
    assert status[status.index("--run-id") + 1] == "20261209T000001Z-ticket-631-1"
    assert first[first.index("--session-limit") + 1] == "25"
    assert not LOCK.exists()


def test_resume_k_completed_runs_drift_and_uses_previous_branch(env):
    init_state(completed=[631])
    fake = Fake()
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    assert fake.drift_calls[0] == ["git", "fetch", "origin"]
    assert ["git", "checkout", "631-slug"] in fake.calls
    (only,) = fake.runs()
    assert only[only.index("--base") + 1] == "631-slug"
    assert not LOCK.exists()


def test_order_changed_halts(env):
    init_state(order=(632, 631))
    fake = Fake()
    result, code = go(fake)
    assert (result["reason"], code) == ("order-changed", 1)
    assert str(epic_state.state_path(CTX, 621)) in result["message"]
    assert fake.argvs == []
    assert not LOCK.exists()


def test_finished_but_unrecorded_node_confirms_without_rerun(env):
    write_plan(order=[631])
    init_state(order=[631])
    write_baseline(631)
    write_run(RUNS / "20261208T000000Z-ticket-631-9", "done")
    fake = Fake(current="631-slug")
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    assert fake.runs() == []
    assert completed()["631"]["branch"] == "631-slug"
    assert not LOCK.exists()


def test_resume_mid_ticket_uses_run_id(env):
    write_plan(order=[631])
    init_state(order=[631])
    old = RUNS / "20261207T000000Z-ticket-631-8"
    old.mkdir(parents=True)
    path = write_baseline(631, str(old))
    write_run(RUNS / "20261208T000000Z-ticket-631-9", "halted")
    fake = Fake(current="631-slug", porcelain=" M a.py\n")
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    (argv,) = fake.runs()
    assert argv[argv.index("--run-id") + 1] == "20261208T000000Z-ticket-631-9"
    assert "--new" not in argv and "--base" not in argv
    assert path.read_text() == str(old)
    assert not any(c[:2] == ["git", "checkout"] for c in fake.calls)
    assert not LOCK.exists()


def test_fresh_state_ignores_leftover_baseline(env):
    write_plan(order=[631])
    write_baseline(631)
    write_run(RUNS / "20261208T000000Z-ticket-631-9", "done")
    fake = Fake()
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    (argv,) = fake.runs()
    assert "--new" in argv


def test_failed_node_halts_without_marking(env):
    fake = Fake()
    fake.phase6 = "failure"
    result, code = go(fake)
    assert (result["reason"], code) == ("confirm:node-failed", 1)
    assert f"{CTX}/baseline-631" in result["message"]
    assert completed() == {}
    assert not LOCK.exists()


def split_fake() -> Fake:
    fake = Fake()
    fake.sub_issues = {632: [642, 641]}
    fake.blocked = {642: [641]}
    return fake


def split_plan() -> None:
    write_plan(order=[631, 632, 633], tickets=[631, 632, 633])


def plan_order() -> list[int]:
    return json.loads(Path("plan.json").read_text())["order"]


def test_split_node_continues_with_sub_issues_on_the_same_stack(env, capsys):
    split_plan()
    fake = split_fake()
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    runs = fake.runs()
    tickets = [a[a.index("--ticket") + 1] for a in runs]
    assert tickets == ["631", "632", "641", "642", "633"]
    bases = [a[a.index("--base") + 1] for a in runs]
    assert bases == [
        "origin/main",
        "631-slug",
        "631-slug",
        "641-slug",
        "642-slug",
    ]
    state = epic_state.load(CTX, 621)
    assert state["order"] == plan_order() == [631, 641, 642, 633]
    assert state["splits"] == {"632": [641, 642]}
    assert set(state["completed"]) == {"631", "641", "642", "633"}
    assert result["completed"] == [631, 641, 642, 633] and result["total"] == 4
    assert json.loads(Path("plan.json").read_text())["tickets"] == [631, 632, 633]
    assert "#632 split into #641, #642" in capsys.readouterr().err
    status = [a for a in fake.argvs if a[2] == "status"][1]
    assert status[status.index("--run-id") + 1] == "20261209T000002Z-ticket-632-1"
    assert not LOCK.exists()


def test_split_summary_lists_the_split_and_the_manual_close(env):
    split_plan()
    go(split_fake())
    summary = (Path(CTX) / "epic-621.summary.txt").read_text()
    assert "- #632 split into #641, #642\n" in summary
    assert "Close #632 by hand" not in summary
    assert "#642's PR closes #632" in summary


def test_split_log_and_summary_show_the_plan_estimate(env, capsys):
    split_plan()
    fake = split_fake()
    fake.split_notes = {"split_estimate_loc": "415", "split_threshold": "300"}
    go(fake)
    detail = "#632 split into #641, #642 (plan estimate 415 LOC, threshold 300)"
    assert detail in capsys.readouterr().err
    summary = (Path(CTX) / "epic-621.summary.txt").read_text()
    assert f"- {detail}\n" in summary


def test_split_log_prints_a_zero_estimate(env, capsys):
    split_plan()
    fake = split_fake()
    fake.split_notes = {"split_estimate_loc": "0", "split_threshold": "300"}
    go(fake)
    assert "plan estimate 0 LOC" in capsys.readouterr().err


def test_no_split_section_without_splits(env):
    go(Fake())
    assert "Split nodes" not in (Path(CTX) / "epic-621.summary.txt").read_text()


def test_rerun_after_a_halt_following_a_split_is_not_order_changed(env):
    split_plan()
    fake = split_fake()
    fake.results[641] = {"status": "halted", "halt_reason": "blocked:x"}
    result, code = go(fake)
    assert (result["reason"], code) == ("node-halted:blocked:x", 1)
    assert plan_order() == epic_state.load(CTX, 621)["order"] == [631, 641, 642, 633]
    plan = epic_runner.load_plan("plan.json")
    assert epic_runner._precheck(CTX, plan, "plan.json") is None
    result, code = go(Fake(current="641-slug"))
    assert (result["status"], code) == ("done", 0)
    assert set(completed()) == {"631", "641", "642", "633"}


@pytest.mark.parametrize(
    ("reason", "why"),
    [("split-none", "none open"), ("split-unreadable", "unreadable")],
)
def test_unusable_split_halts_with_a_hint_that_works(env, reason, why):
    split_plan()
    fake = Fake()
    if reason == "split-none":
        fake.sub_issues = {632: []}
    else:
        fake.sub_issues = {632: [641]}
        fake.api_fails = True
    before = (Path("plan.json").read_text(), epic_state.state_path(CTX, 621))
    result, code = go(fake)
    assert (result["reason"], code) == (f"confirm:{reason}", 1)
    message = result["message"]
    assert (
        f"node #632's plan step split it, but its sub-issues could not be used ({why})"
        in message
    )
    assert "fix the sub-issues (or close/replan #632) and re-run" in message
    assert "a re-run re-reads the sub-issues" in message
    assert "baseline" not in message
    assert Path("plan.json").read_text() == before[0]
    state = epic_state.load(CTX, 621)
    assert state["order"] == [631, 632, 633] and "splits" not in state
    assert (Path(CTX) / "baseline-632").exists()


def test_unusable_split_hint_works_on_rerun(env):
    split_plan()
    fake = Fake()
    fake.sub_issues = {632: []}
    go(fake)
    fake = split_fake()
    fake.results[632] = {"status": "done"}
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    assert [a[a.index("--ticket") + 1] for a in fake.runs()] == ["641", "642", "633"]


def test_split_into_known_tickets_halts_without_changes(env):
    split_plan()
    fake = Fake()
    fake.sub_issues = {632: [633]}
    plan_before = Path("plan.json").read_text()
    result, code = go(fake)
    assert (result["reason"], code) == ("confirm:split-failed", 1)
    assert "node #632's split could not be applied" in result["message"]
    assert "already known" in result["message"]
    assert Path("plan.json").read_text() == plan_before
    assert epic_state.load(CTX, 621)["order"] == [631, 632, 633]


def test_split_halts_when_the_plan_file_cannot_be_rewritten(env, monkeypatch):
    split_plan()

    def fail(plan_file, plan):
        raise OSError("disk full")

    monkeypatch.setattr(epic_runner, "_write_order", fail)
    result, code = go(split_fake())
    assert (result["reason"], code) == ("confirm:split-plan-unwritten", 1)
    assert "recorded in the state file" in result["message"]
    assert "[631, 641, 642, 633]" in result["message"]
    assert "disk full" in result["message"]
    assert epic_state.load(CTX, 621)["splits"] == {"632": [641, 642]}
    assert plan_order() == [631, 632, 633]


def orphaned_split(*splits) -> None:
    split_plan()
    init_state(order=(631, 632, 633), completed=(631,))
    for parent, subs in splits:
        epic_state.replace_node(CTX, 621, parent, subs)


def test_rerun_heals_plan_left_behind_by_a_crashed_split(env, capsys):
    orphaned_split((632, [641, 642]))
    fake = Fake(current="631-slug")
    fake.sub_issues = {}
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    plan = json.loads(Path("plan.json").read_text())
    assert plan["order"] == [631, 641, 642, 633]
    assert plan["tickets"] == [631, 632, 633]
    err = capsys.readouterr().err
    assert (
        "plan order healed from split state: [631, 632, 633] -> [631, 641, 642, 633]"
    ) in err


def test_precheck_heals_plan_left_behind_by_a_crashed_split(env, capsys):
    orphaned_split((632, [641, 642]))
    plan = epic_runner.load_plan("plan.json")
    assert epic_runner._precheck(CTX, plan, "plan.json") is None
    assert plan_order() == [631, 641, 642, 633]
    assert "plan order healed from split state" in capsys.readouterr().err


def test_precheck_heals_when_dag_dropped_a_completed_node(env):
    orphaned_split((632, [641, 642]))
    write_plan(order=[632, 633], tickets=[632, 633])
    plan = epic_runner.load_plan("plan.json")
    assert epic_runner._precheck(CTX, plan, "plan.json") is None
    assert plan_order() == [631, 641, 642, 633]


def test_precheck_still_halts_when_a_pending_node_is_missing(env):
    orphaned_split((632, [641, 642]))
    write_plan(order=[631, 632], tickets=[631, 632])
    plan = epic_runner.load_plan("plan.json")
    halt = epic_runner._precheck(CTX, plan, "plan.json")
    assert halt is not None
    assert halt[0]["reason"] == "order-changed"


def test_nested_split_heals(env):
    orphaned_split((632, [641, 642]), (641, [651, 652]))
    plan = epic_runner.load_plan("plan.json")
    assert epic_runner._precheck(CTX, plan, "plan.json") is None
    assert plan_order() == [631, 651, 652, 642, 633]


def test_unrelated_order_mismatch_still_halts(env):
    orphaned_split((632, [641, 642]))
    for order in ([633, 632, 631], [631, 633]):
        write_plan(order=order, tickets=order)
        plan = epic_runner.load_plan("plan.json")
        halt = epic_runner._precheck(CTX, plan, "plan.json")
        assert halt is not None
        assert (halt[0]["reason"], halt[1]) == ("order-changed", 1)
        assert plan_order() == order


def test_failed_heal_write_halts_order_changed(env, monkeypatch):
    orphaned_split((632, [641, 642]))

    def fail(plan_file, plan):
        raise OSError("disk full")

    monkeypatch.setattr(epic_runner, "_write_order", fail)
    result, code = go(Fake(current="631-slug"))
    assert (result["reason"], code) == ("order-changed", 1)
    for text in ("[631, 632, 633]", "[631, 641, 642, 633]", "disk full"):
        assert text in result["message"]
    assert plan_order() == [631, 632, 633]


def test_stale_lock_reclaimed(env, capsys):
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    LOCK.mkdir(parents=True)
    (LOCK / "info").write_text(f"pid={child.pid}\nstarted=x\n")
    result, code = go(Fake())
    assert (result["status"], code) == ("done", 0)
    assert f"reclaimed stale lock (pid {child.pid})" in capsys.readouterr().err
    assert not LOCK.exists()


def test_reclaim_skipped_while_gate_held(env):
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    LOCK.mkdir(parents=True)
    (LOCK / "info").write_text(f"pid={child.pid}\nstarted=x\n")
    gate = os.open(f"{LOCK}.reclaim", os.O_CREAT | os.O_RDWR)
    fcntl.flock(gate, fcntl.LOCK_EX)
    try:
        got = epic_runner._take_lock(CTX, 621)
    finally:
        os.close(gate)
    assert got["reason"] == "held"
    assert LOCK.exists()


def test_reclaim_skipped_when_owner_changed(env, monkeypatch):
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    LOCK.mkdir(parents=True)
    (LOCK / "info").write_text(f"pid={child.pid}\nstarted=x\n")
    pids = iter([child.pid, os.getpid()])
    monkeypatch.setattr(epic_runner, "_lock_pid", lambda cd, epic: next(pids))
    got = epic_runner._take_lock(CTX, 621)
    assert got["reason"] == "held"
    assert LOCK.exists()


def test_live_lock_refused(env):
    LOCK.mkdir(parents=True)
    (LOCK / "info").write_text(f"pid={os.getpid()}\nstarted=x\n")
    fake = Fake()
    result, code = go(fake)
    assert (result["reason"], code) == ("lock-held", 1)
    assert result["message"].startswith("Halt: ")
    assert result["message"].endswith(
        "Stack stopped after 0/2 nodes. Remaining: 631, 632."
    )
    assert LOCK.exists()
    assert fake.argvs == []


def test_all_complete_returns_done_without_capability(env):
    init_state(completed=[631, 632])
    fake = Fake()
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    assert fake.argvs == []
    assert not LOCK.exists()


def test_node_timeout_halts_and_unlocks(env):
    fake = Fake()
    fake.run_timed_out = True
    result, code = go(fake)
    assert (result["reason"], code) == ("timeout", 1)
    assert result["message"].endswith(
        "Stack stopped after 0/2 nodes. Remaining: 631, 632."
    )
    assert not LOCK.exists()


def test_launch_child_kills_group_on_timeout(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(epic_runner, "_GRACE_S", 1)
    procs = []
    real = subprocess.Popen

    def spy(*args, **kwargs):
        procs.append(real(*args, **kwargs))
        return procs[-1]

    monkeypatch.setattr(subprocess, "Popen", spy)
    code = (
        "import signal,time; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"
    )
    res = epic_runner.launch_child([sys.executable, "-c", code], 1, tmp_path / "n")
    assert res["timed_out"] is True
    with pytest.raises(ProcessLookupError):
        os.killpg(procs[0].pid, 0)


def test_launch_child_sends_sigterm_when_interrupted(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(epic_runner, "_GRACE_S", 5)
    ready, marker = tmp_path / "ready", tmp_path / "marker"
    code = (
        "import pathlib,signal,sys,time\n"
        "def h(*a):\n"
        f"    pathlib.Path({str(marker)!r}).write_text('term')\n"
        "    sys.exit(0)\n"
        "signal.signal(signal.SIGTERM, h)\n"
        f"pathlib.Path({str(ready)!r}).write_text('')\n"
        "time.sleep(60)\n"
    )
    procs = []
    real_popen, real_wait = subprocess.Popen, subprocess.Popen.wait

    def spy(*args, **kwargs):
        procs.append(real_popen(*args, **kwargs))
        return procs[-1]

    interrupted = []

    def wait(self, timeout=None):
        if not interrupted:
            interrupted.append(True)
            deadline = time.monotonic() + 10
            while not ready.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            raise KeyboardInterrupt
        return real_wait(self, timeout)

    monkeypatch.setattr(subprocess, "Popen", spy)
    monkeypatch.setattr(real_popen, "wait", wait)
    with pytest.raises(KeyboardInterrupt):
        epic_runner.launch_child([sys.executable, "-c", code], 60, tmp_path / "n")
    assert marker.read_text() == "term"
    assert procs[0].returncode == 0
    with pytest.raises(ProcessLookupError):
        os.killpg(procs[0].pid, 0)


def test_launch_child_kills_recorded_grandchild_after_sigkill(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(epic_runner, "_GRACE_S", 1)
    code = (
        "import json,os,signal,subprocess,sys,time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "child = subprocess.Popen(\n"
        "    [sys.executable, '-c', 'import time; time.sleep(60)'],\n"
        "    start_new_session=True,\n"
        ")\n"
        "os.makedirs('.context/runs/r1')\n"
        "with open('.context/runs/r1/run.json', 'w') as f:\n"
        "    json.dump({'runner': {'pid': os.getpid(), 'child_pgid': child.pid}}, f)\n"
        "time.sleep(60)\n"
    )
    record = RUNS / "r1" / "run.json"
    try:
        epic_runner.launch_child([sys.executable, "-c", code], 3, tmp_path / "n")
        assert record.exists(), "node never recorded its child"
        grandchild = json.loads(record.read_text())["runner"]["child_pgid"]
        deadline = time.monotonic() + 5
        with pytest.raises(ProcessLookupError):
            while time.monotonic() < deadline:
                os.kill(grandchild, 0)
                time.sleep(0.05)
    finally:
        if record.exists():
            grandchild = json.loads(record.read_text())["runner"]["child_pgid"]
            with contextlib.suppress(ProcessLookupError):
                os.kill(grandchild, signal.SIGKILL)


def test_kill_recorded_child_only_kills_this_runners_valid_group(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(epic_runner, "_killpg", lambda *a: calls.append(a))
    records = [{"runner": {"pid": 99, "child_pgid": 555}}]
    records += [
        {"runner": {"pid": 42, "child_pgid": bad}}
        for bad in (0, 1, -5, "7", None, os.getpgrp())
    ]
    records += [{}, [], {"runner": []}, {"runner": {"pid": 42, "child_pgid": 777}}]
    for i, text in enumerate(["not json", *map(json.dumps, records)]):
        (tmp_path / f"r{i:02}").mkdir()
        (tmp_path / f"r{i:02}" / "run.json").write_text(text)
    epic_runner._kill_recorded_child(42, 0, str(tmp_path))
    assert calls == [(777, signal.SIGKILL)]


def test_kill_recorded_child_ignores_record_older_than_node(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(epic_runner, "_killpg", lambda *a: calls.append(a))
    since = time.time()
    for name, pgid, age in (("old", 555, 60), ("coarse", 777, 0.5)):
        record = tmp_path / name / "run.json"
        record.parent.mkdir()
        record.write_text(json.dumps({"runner": {"pid": 42, "child_pgid": pgid}}))
        os.utime(record, (since - age, since - age))
    epic_runner._kill_recorded_child(42, since, str(tmp_path))
    assert calls == [(777, signal.SIGKILL)]


def test_kill_recorded_child_warns_and_continues_on_permission_error(
    tmp_path, monkeypatch, capsys
):
    calls = []

    def killpg(pgid, sig):
        calls.append(pgid)
        if pgid == 555:
            raise PermissionError

    monkeypatch.setattr(epic_runner, "_killpg", killpg)
    for name, pgid in (("a", 555), ("b", 777)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "run.json").write_text(
            json.dumps({"runner": {"pid": 42, "child_pgid": pgid}})
        )
    epic_runner._kill_recorded_child(42, 0, str(tmp_path))
    assert sorted(calls) == [555, 777]
    assert "Warning: cannot signal process group 555" in capsys.readouterr().err


def test_stop_sweeps_when_grace_wait_is_interrupted(monkeypatch):
    kills, sweeps = [], []
    monkeypatch.setattr(epic_runner, "_killpg", lambda *a: kills.append(a))
    monkeypatch.setattr(
        epic_runner, "_kill_recorded_child", lambda *a: sweeps.append(a)
    )

    class Proc:
        pid = 4242
        waits = 0

        def wait(self, timeout=None):
            self.waits += 1
            if self.waits == 1:
                raise KeyboardInterrupt

        def poll(self):
            return None

    with pytest.raises(KeyboardInterrupt):
        epic_runner._stop(Proc(), 123.0)
    assert (4242, signal.SIGKILL) in kills
    assert sweeps == [(4242, 123.0)]


@pytest.mark.parametrize("remaining", [{"five_hour": 10}, {"seven_day": 2}])
def test_low_usage_halts_before_prepare(env, remaining):
    fake = Fake()
    fake.preflight.update(usage_verdict="low", remaining=remaining)
    result, code = go(fake)
    assert (result["reason"], code) == ("low-usage", 3)
    assert ["git", "status", "--porcelain"] not in fake.calls
    assert not LOCK.exists()


def test_unknown_usage_continues_with_log(env, capsys):
    fake = Fake()
    fake.preflight.update(usage_verdict="unknown", remaining={})
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    assert "no usage reading before #631" in capsys.readouterr().err


def test_preflight_denial_halts_before_any_node(env):
    fake = Fake()
    fake.preflight.update(ok=False, message="Bash(git:*) is denied")
    result, code = go(fake)
    assert (result["reason"], code) == ("preflight", 1)
    assert "Bash(git:*) is denied" in result["message"]
    assert fake.runs() == []
    assert not LOCK.exists()


def test_preflight_usage_exhausted_is_resumable(env):
    fake = Fake()
    fake.preflight.update(ok=False, usage_exhausted=True, message="subtype=error")
    result, code = go(fake)
    assert (result["reason"], code) == ("usage-exhausted", 3)
    assert fake.runs() == []
    assert not LOCK.exists()


def test_dirty_tree_halts_at_prepare(env):
    fake = Fake(porcelain=" M a.py\n")
    result, code = go(fake)
    assert (result["reason"], code) == ("prepare", 1)
    assert result["message"].startswith("Halt: working tree is not clean")
    assert result["message"].count("Halt:") == 1
    assert fake.runs() == []
    assert not LOCK.exists()


@pytest.mark.parametrize(
    "fields",
    [{"order": ["631"]}, {"order": [True]}, {"order": [631, 631]}, {"repo": "o/$(rm)"}],
)
def test_invalid_plan_halts_before_lock(env, fields):
    write_plan(**fields)
    fake = Fake()
    result, code = go(fake)
    assert (result["reason"], code) == ("invalid-plan", 1)
    if "repo" in fields:
        assert result["message"].endswith(
            "Stack stopped after 0/2 nodes. Remaining: 631, 632."
        )
    assert not Path(CTX).exists()
    assert fake.argvs == []


def test_usage_exhausted_halts_resumably_then_resumes_run_id(env):
    write_plan(order=[631])
    fake = Fake()
    fake.results[631] = {"status": "halted", "halt_reason": "usage-exhausted"}
    result, code = go(fake)
    assert (result["reason"], code) == ("usage-exhausted", 3)
    assert completed() == {}
    assert not fake.pr_viewed()
    assert not LOCK.exists()

    fake.results.clear()
    fake.argvs.clear()
    fake.porcelain = " M a.py\n"
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    first = fake.runs()[0]
    assert first[first.index("--run-id") + 1] == "20261209T000001Z-ticket-631-1"


def test_node_runner_other_halt_does_not_confirm(env):
    fake = Fake()
    fake.results[631] = {"status": "halted", "halt_reason": "timeout:implement"}
    result, code = go(fake)
    assert (result["reason"], code) == ("node-halted:timeout:implement", 1)
    assert not fake.pr_viewed()
    assert not LOCK.exists()


def test_node_blocked_halt_line_shows_child_error(env):
    fake = Fake()
    fake.results[631] = {
        "status": "halted",
        "halt_reason": "blocked:implement",
        "error": "'sso token expired'",
    }
    result, code = go(fake)
    assert (result["reason"], code) == ("node-halted:blocked:implement", 1)
    assert "halted: blocked:implement: 'sso token expired'" in result["message"]


def test_capability_missing_new_flag_halts(env):
    (env / "tp/1.0/scripts/pickup_runner.py").write_text("run only\n")
    fake = Fake()
    result, code = go(fake)
    assert (result["reason"], code) == ("capability", 1)
    assert fake.argvs == []
    assert not LOCK.exists()


def test_main_invalid_args_prints_one_json_line(capsys):
    assert epic_runner.main(["run"]) == 2
    out = capsys.readouterr().out.splitlines()
    assert [json.loads(line) for line in out] == [
        {"status": "failed", "error": "invalid arguments"}
    ]


def test_main_rejects_non_positive_node_timeout(capsys):
    argv = ["run", "--plan-file", "p", "--node-timeout", "0"]
    assert epic_runner.main(argv) == 2


def test_status_reports_state_and_lock(env):
    init_state()
    LOCK.mkdir(parents=True)
    (LOCK / "info").write_text(f"pid={os.getpid()}\nstarted=2026-12-09T00:00:00Z\n")
    fake = Fake()
    result = epic_runner.status(621, deps=deps(fake))
    assert result["state"] == epic_state.load(CTX, 621)
    assert result["lock"] == {
        "held": True,
        "pid": os.getpid(),
        "since": "2026-12-09T00:00:00Z",
        "alive": True,
    }
    assert result["next_node"] == 631
    assert result["node_run"] is None
    assert fake.argvs == []


def test_status_reports_pending_node_run(env):
    init_state()
    write_baseline(631)
    write_run(RUNS / "20261208T000000Z-ticket-631-9", "halted")
    fake = Fake()
    result = epic_runner.status(621, deps=deps(fake))
    assert result["lock"]["held"] is False
    assert result["node_run"] == fake.status
    (argv,) = fake.argvs
    assert argv[2:] == ["status", "--run-id", "20261208T000000Z-ticket-631-9"]


def test_start_invalid_plan_fails_in_foreground(env, monkeypatch, capsys):
    write_plan(order=[])

    def boom(*args, **kwargs):
        raise AssertionError("spawned")

    monkeypatch.setattr(subprocess, "Popen", boom)
    assert epic_runner.main(["start", "--plan-file", "plan.json"]) == 1
    (line,) = capsys.readouterr().out.splitlines()
    assert json.loads(line)["reason"] == "invalid-plan"


def start_cli(monkeypatch, capsys) -> tuple[dict, int, Mock]:
    popen = Mock(return_value=Mock(pid=4242))
    monkeypatch.setattr(epic_runner.subprocess, "Popen", popen)
    code = epic_runner.main(["start", "--plan-file", "plan.json"])
    out, err = capsys.readouterr()
    assert err == ""
    return json.loads(out), code, popen


@pytest.mark.parametrize("info", [f"pid={os.getpid()}\nstarted=x\n", "garbage\n", None])
def test_start_refuses_held_lock(env, monkeypatch, capsys, info):
    LOCK.mkdir(parents=True)
    if info:
        (LOCK / "info").write_text(info)
    result, code, popen = start_cli(monkeypatch, capsys)
    assert (result["status"], result["reason"], code) == ("halted", "lock-held", 1)
    assert result["message"].startswith("Halt: epic #621 is locked")
    popen.assert_not_called()
    assert LOCK.exists()


def test_start_halts_when_lock_cannot_be_created(env, monkeypatch, capsys):
    monkeypatch.setattr(
        epic_runner.epic_node,
        "lock",
        lambda *a, **k: {"status": "halt", "reason": "mkdir-failed"},
    )
    result, code, popen = start_cli(monkeypatch, capsys)
    assert (result["status"], result["reason"], code) == ("halted", "lock-failed", 1)
    popen.assert_not_called()


def test_start_refuses_changed_order(env, monkeypatch, capsys):
    init_state(order=(632, 631))
    result, code, popen = start_cli(monkeypatch, capsys)
    assert (result["status"], result["reason"], code) == ("halted", "order-changed", 1)
    popen.assert_not_called()
    assert not LOCK.exists()


@pytest.mark.parametrize("stale", [False, True])
def test_start_launches_and_leaves_no_lock(env, monkeypatch, capsys, stale):
    if stale:
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        LOCK.mkdir(parents=True)
        (LOCK / "info").write_text(f"pid={child.pid}\nstarted=x\n")
    result, code, popen = start_cli(monkeypatch, capsys)
    assert (result["status"], result["pid"], code) == ("started", 4242, 0)
    popen.assert_called_once()
    assert not LOCK.exists()
    assert epic_state.load(CTX, 621) is None


def test_failed_result_halts_node_output(env):
    fake = Fake()
    fake.results[631] = {"status": "failed", "error": "invalid arguments"}
    result, code = go(fake)
    assert (result["reason"], code) == ("node-output", 1)
    assert "invalid arguments" in result["message"]
    assert not fake.pr_viewed()
    assert not LOCK.exists()


def test_confirm_only_node_does_not_reread_usage_status(env):
    init_state()
    write_baseline(631)
    write_run(RUNS / "20261208T000000Z-ticket-631-9", "done")
    fake = Fake(current="631-slug")
    fake.status = {"state": "done", "usage_verdict": "low"}
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    assert fake.subcommands() == ["preflight", "run"]
    (argv,) = fake.runs()
    assert "--new" in argv and argv[argv.index("--ticket") + 1] == "632"


RESULT = Path(CTX) / "epic-621.result.json"
REPO_SKILL = str(
    Path(epic_runner.__file__).resolve().parents[2]
    / "ticket-pickup/skills/ticket-pickup/SKILL.md"
)
DONE = {
    "status": "done",
    "completed": [631, 632],
    "total": 2,
    "stack_link": "Stack link: linked",
    "web_check": "PASS",
    "summary": "s.txt",
}
HALTED = epic_runner._halt(
    "node-halted:permission-denied:plan",
    "node #631 halted: permission-denied:plan",
    [631, 632],
    {},
)[0]


def test_run_records_result_file(env, monkeypatch):
    result, _ = go(Fake())
    assert json.loads(RESULT.read_text()) == result
    fake = Fake()
    fake.results[631] = {"status": "halted", "halt_reason": "timeout:implement"}
    shutil.rmtree(Path(CTX) / "epic-pickup")
    result, _ = go(fake)
    assert result["status"] == "halted"
    assert json.loads(RESULT.read_text()) == result

    def boom(*a):
        raise RuntimeError("boom")

    monkeypatch.setattr(epic_runner, "_loop", boom)
    with pytest.raises(RuntimeError):
        go(Fake())
    assert json.loads(RESULT.read_text()) == {
        "status": "failed",
        "error": "RuntimeError: boom",
    }
    assert not LOCK.exists()


def test_start_clears_stale_result(env, monkeypatch, capsys):
    RESULT.parent.mkdir(parents=True)
    RESULT.write_text(json.dumps(DONE))
    result, _, _ = start_cli(monkeypatch, capsys)
    assert result["status"] == "started"
    assert not RESULT.exists()


def hold_lock(pid: int | None = None) -> None:
    LOCK.mkdir(parents=True, exist_ok=True)
    (LOCK / "info").write_text(f"pid={pid or os.getpid()}\nstarted=x\n")


def write_result(result) -> None:
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(result if isinstance(result, str) else json.dumps(result))


def node_run(ticket: int, **runner) -> Path:
    if not (Path(CTX) / f"baseline-{ticket}").exists():
        write_baseline(ticket)
    run = RUNS / f"20261210T000000Z-ticket-{ticket}-1"
    run.mkdir(parents=True, exist_ok=True)
    (run / "run.json").write_text(json.dumps({"runner": runner}))
    return run


def finish(result=DONE):
    def apply():
        write_result(result)
        shutil.rmtree(LOCK, ignore_errors=True)

    return apply


def noop():
    pass


def stepper(*changes):
    pending = list(changes)
    calls: list[float] = []

    def sleep(seconds: float) -> None:
        calls.append(seconds)
        if not pending:
            pytest.fail("watch kept polling")
        pending.pop(0)()

    sleep.calls = calls
    return sleep


def watch(sleep, skill_glob: str | None = None) -> int:
    d = deps(Fake())
    if skill_glob:
        d.skill_glob = skill_glob
    return epic_runner.watch(621, deps=d, sleep=sleep)


def watch_lines(capsys) -> list[str]:
    lines = capsys.readouterr().out.splitlines()
    for line in lines:
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ \S.*", line)
    return [line.split(" ", 1)[1] for line in lines]


RUNNING = {"state": "running", "step_started_at": "2026-12-10T00:00:00Z"}


def test_watch_reports_progress_then_done(env, capsys):
    init_state()
    hold_lock()
    node_run(631, **RUNNING, step="plan")

    def last():
        epic_state.mark_complete(CTX, 621, 632, "632-slug", "https://x/pull/632")
        finish()()

    sleep = stepper(
        lambda: node_run(631, **RUNNING, step="implement"),
        lambda: epic_state.mark_complete(
            CTX, 621, 631, "631-slug", "https://x/pull/631"
        ),
        last,
    )
    assert watch(sleep) == 0
    lines = watch_lines(capsys)
    assert lines[:-1] == [
        "node #631 started (1/2)",
        "node #631 step plan",
        "node #631 step implement",
        "node #631 done: https://x/pull/631",
        "node #632 started (2/2)",
        "node #632 done: https://x/pull/632",
    ]
    assert lines[-1] == (
        "run ended: done, 2/2 nodes; Stack link: linked; web check: PASS; "
        "summary: s.txt"
    )
    assert sleep.calls == [epic_runner._POLL_S] * 3


def test_watch_silent_while_nothing_changes(env, capsys):
    init_state()
    hold_lock()
    run = node_run(631, **RUNNING, step="plan", last_activity="a")
    sleep = stepper(
        lambda: node_run(631, **RUNNING, step="plan", last_activity="b"),
        lambda: node_run(631, **RUNNING, step="plan", last_activity="c"),
        lambda: (run / "run.json").write_text('{"runner": {"st'),
        lambda: (run / "run.json").unlink(),
        finish(),
    )
    assert watch(sleep) == 0
    lines = watch_lines(capsys)
    assert lines[:2] == ["node #631 started (1/2)", "node #631 step plan"]
    assert len(lines) == 3 and lines[2].startswith("run ended: done")


def test_watch_halt_names_reason_hint_and_resume(env, capsys):
    init_state()
    node_run(631, state="halted", halt_hint="Bash: rm x")
    write_result(HALTED)
    assert watch(stepper(), REPO_SKILL) == 1
    (line,) = watch_lines(capsys)
    assert line.startswith("run ended: halted (node-halted:permission-denied:plan): ")
    assert "Bash: rm x" in line
    assert "epic_runner.py start --plan-file" in line
    assert line.endswith("epic-621.plan.json")


def test_watch_reports_dead_runner(env, capsys):
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    hold_lock(child.pid)
    assert watch(stepper()) == 1
    (line,) = watch_lines(capsys)
    assert line.startswith(
        f"run ended: no result recorded; runner pid {child.pid} was killed or crashed"
    )
    assert f"{CTX}/epic-621.log" in line
    assert "epic_runner.py start --plan-file" in line


@pytest.mark.parametrize("replaced", [False, True])
def test_watch_reports_lock_lost(env, capsys, replaced):
    hold_lock()

    def change():
        if replaced:
            hold_lock(os.getppid())
        else:
            shutil.rmtree(LOCK)

    assert watch(stepper(change)) == 1
    (line,) = watch_lines(capsys)
    assert line.startswith(
        "run ended: no result recorded; lock lost or runner interrupted"
    )
    assert "epic_runner.py start --plan-file" in line


def test_watch_waits_for_lock_after_start(env, capsys):
    sleep = stepper(hold_lock, *[noop] * epic_runner._GRACE_POLLS, finish())
    assert watch(sleep) == 0
    (line,) = watch_lines(capsys)
    assert line.startswith("run ended: done")


def test_watch_without_runner_ends(env, capsys):
    sleep = stepper(*[noop] * epic_runner._GRACE_POLLS)
    assert watch(sleep) == 1
    (line,) = watch_lines(capsys)
    assert line.startswith(
        "run ended: no runner holds the lock and none recorded a result"
    )
    assert len(sleep.calls) == epic_runner._GRACE_POLLS


def test_watch_after_end_prints_end_line(env, capsys):
    init_state(completed=[631, 632])
    write_result(DONE)
    assert watch(stepper()) == 0
    lines = watch_lines(capsys)
    assert lines[:2] == [
        "node #631 done: https://x/pull/631",
        "node #632 done: https://x/pull/632",
    ]
    assert len(lines) == 3 and lines[2].startswith("run ended: done")


def test_watch_cli_flushes_each_line(env):
    init_state()
    hold_lock()
    script = str(Path(epic_runner.__file__).resolve())
    proc = subprocess.Popen(
        [sys.executable, script, "watch", "--epic", "621"],
        stdout=subprocess.PIPE,
        cwd=env,
    )
    try:
        ready, _, _ = select.select([proc.stdout], [], [], 10)
        assert ready and proc.poll() is None
        assert "node #631 started (1/2)" in proc.stdout.readline().decode()
    finally:
        proc.kill()
        proc.wait()


def test_watch_reports_own_failure(env, capsys, monkeypatch):
    def boom(*a):
        raise RuntimeError("boom")

    monkeypatch.setattr(epic_runner, "_lock_info", boom)
    assert watch(stepper()) == 1
    assert watch_lines(capsys) == [
        f"watch failed: boom; the runner may still be running; log: {CTX}/epic-621.log"
    ]


def test_watch_restart_reports_earlier_completions(env, capsys):
    init_state(completed=[631])
    hold_lock()
    node_run(632, **RUNNING, step="implement")
    assert watch(stepper(finish())) == 0
    lines = watch_lines(capsys)
    assert lines[:3] == [
        "node #631 done: https://x/pull/631",
        "node #632 started (2/2)",
        "node #632 step implement",
    ]


def test_watch_ignores_truncated_result(env, capsys):
    write_result('{"status": "do')
    assert watch(stepper(*[noop] * epic_runner._GRACE_POLLS)) == 1
    out, err = capsys.readouterr()
    assert "run ended: no runner" in out and "Traceback" not in out + err


def test_watch_redacts_free_text(env, capsys):
    init_state()
    hint = "token: abc12345678 " + "x" * 600
    node_run(631, state="halted", halt_hint=hint)
    write_result(HALTED)
    assert watch(stepper(), REPO_SKILL) == 1
    (line,) = watch_lines(capsys)
    assert "[REDACTED]" in line and "abc12345678" not in line
    assert "x" * 500 not in line
    assert line.endswith("epic-621.plan.json")


@pytest.mark.parametrize("with_run", [True, False])
def test_watch_halt_without_run_json(env, capsys, with_run):
    init_state()
    if with_run:
        node_run(631, state="halted", halt_hint="Bash: rm x")
    write_result(HALTED)
    assert watch(stepper(), REPO_SKILL) == 1
    (line,) = watch_lines(capsys)
    assert line.startswith("run ended: halted (")
    assert ("Bash: rm x" in line) is with_run
    assert "Remaining: 631, 632" in line


def test_watch_reports_state_error_once(env, capsys):
    init_state()
    path = epic_state.state_path(CTX, 621)
    good = path.read_text()
    hold_lock()
    path.write_text("{")

    def restore():
        path.write_text(good)
        finish()()

    assert watch(stepper(noop, restore)) == 0
    lines = watch_lines(capsys)
    assert [x for x in lines if x.startswith("watch:")] == [lines[0]]
    assert lines[-1].startswith("run ended: done")


@pytest.mark.parametrize("loadable", [True, False])
def test_watch_failed_result_redacts_or_omits_error(env, capsys, loadable):
    write_result({"status": "failed", "error": "boom token: abc12345678"})
    glob = REPO_SKILL if loadable else str(env / "missing/SKILL.md")
    assert watch(stepper(), glob) == 1
    (line,) = watch_lines(capsys)
    assert line.startswith("run ended: failed")
    assert "abc12345678" not in line
    assert ("[REDACTED]" in line) is loadable
    assert (f"log: {CTX}/epic-621.log" in line) is not loadable
    assert line.endswith("epic-621.plan.json")


def test_run_records_nothing_on_system_exit(env, monkeypatch):
    def stop(*a):
        raise SystemExit(143)

    monkeypatch.setattr(epic_runner, "_loop", stop)
    with pytest.raises(SystemExit):
        go(Fake())
    assert not RESULT.exists()
    assert not LOCK.exists()


def test_say_collapses_hostile_text_to_one_line(capsys):
    epic_runner._say("a\nrun ended: done \x1b[2J‮ b")
    assert watch_lines(capsys) == ["a run ended: done [2J b"]


def test_record_reports_failed_write_and_continues(tmp_path, monkeypatch, capsys):
    def refuse(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(epic_runner.os, "replace", refuse)
    epic_runner._record(str(tmp_path), 621, {"status": "done"})
    assert "could not write" in capsys.readouterr().err
    assert not (tmp_path / "epic-621.result.json").exists()


PR642 = "https://github.com/o/r/pull/642"


def split_summary() -> str:
    return (Path(CTX) / "epic-621.summary.txt").read_text()


def test_last_sub_issue_pr_gets_the_closing_reference(env):
    fake = split_fake()
    split_plan()
    go(fake)
    assert len(fake.edits()) == 1
    assert fake.edits()[0][3] == PR642
    assert fake.edits()[0][5] == "Closes #632"


@pytest.mark.parametrize(
    "body,edits",
    [("Closes #632", 0), ("fixes #632", 0), ("Closes #6320", 1), ("hello", 1)],
)
def test_existing_closing_reference_is_not_duplicated(env, body, edits):
    fake = split_fake()
    fake.prs[PR642] = {"body": body}
    split_plan()
    go(fake)
    assert len(fake.edits()) == edits
    assert "Close #632 by hand" not in split_summary()


def test_no_edit_without_splits(env):
    fake = Fake()
    go(fake)
    assert fake.edits() == []


def test_failed_edit_keeps_the_by_hand_line(env):
    fake = split_fake()
    fake.edit_fails = True
    split_plan()
    go(fake)
    assert "Close #632 by hand once #642 merges" in split_summary()


@pytest.mark.parametrize(
    "case", ["no-url", "bad-url", "merged", "view-raises", "non-json"]
)
def test_uncovered_cases_keep_the_by_hand_line(env, case, monkeypatch):
    fake = split_fake()
    split_plan()
    if case == "merged":
        fake.prs[PR642] = {"state": "MERGED"}
    elif case == "view-raises":
        fake.view_error = "raise"
    elif case == "non-json":
        fake.view_error = "not json"
    else:
        real = epic_state.mark_complete

        def mark(cd, epic, t, branch, url, size=None):
            bad = "" if case == "no-url" else "bad"
            real(cd, epic, t, branch, bad if t == 642 else url, size=size)

        monkeypatch.setattr(epic_state, "mark_complete", mark)
    result, _ = go(fake)
    assert result["status"] == "done"
    assert fake.edits() == []
    assert "Close #632 by hand once #642 merges" in split_summary()


def test_null_body_is_treated_as_empty(env):
    fake = split_fake()
    fake.prs[PR642] = {"body": None}
    split_plan()
    go(fake)
    assert fake.edits()[0][5] == "Closes #632"


def test_body_is_passed_as_one_argv_element(env):
    body = "a `b` $(c) \"d\" 'e'\nline2"
    fake = split_fake()
    fake.prs[PR642] = {"body": body}
    split_plan()
    go(fake)
    assert fake.edits()[0][5] == f"{body}\n\nCloses #632"


def _recording_shell(calls):
    bodies: dict[str, str] = {}

    def sh(cmd):
        calls.append(cmd)
        if cmd[2] == "edit":
            bodies[cmd[3]] = cmd[5]
        return json.dumps({"state": "OPEN", "body": bodies.get(cmd[3], "")})

    return sh


def _pr(n):
    return f"https://github.com/o/r/pull/{n}"


def test_nested_split_targets_the_deepest_last_leaf():
    splits = {"632": [641, 642], "642": [651, 652]}
    done = {str(n): {"pr_url": _pr(n)} for n in (641, 651, 652)}
    calls: list[list[str]] = []
    leaves, uncovered = epic_runner._close_split_parents(
        splits, done, _recording_shell(calls)
    )
    assert (leaves, uncovered) == ({"632": 652, "642": 652}, set())
    edits = [c for c in calls if c[2] == "edit"]
    assert {c[3] for c in edits} == {_pr(652)}
    assert "Closes #632" in edits[-1][5] and "Closes #642" in edits[-1][5]


def test_cyclic_splits_are_uncovered_not_a_hang():
    _, uncovered = epic_runner._close_split_parents(
        {"1": [2], "2": [1]}, {}, _recording_shell([])
    )
    assert uncovered == {"1", "2"}


def test_two_splits_edit_two_leaf_prs():
    splits = {"632": [641, 642], "633": [643]}
    done = {str(n): {"pr_url": _pr(n)} for n in (642, 643)}
    calls: list[list[str]] = []
    _, uncovered = epic_runner._close_split_parents(
        splits, done, _recording_shell(calls)
    )
    assert uncovered == set()
    edits = {c[3]: c[5] for c in calls if c[2] == "edit"}
    assert edits == {_pr(642): "Closes #632", _pr(643): "Closes #633"}


def test_second_finish_issues_no_second_edit(env):
    fake = split_fake()
    split_plan()
    go(fake)
    state = epic_state.load(CTX, 621)
    epic_runner._finish(epic_runner.load_plan("plan.json"), state, deps(fake))
    assert len(fake.edits()) == 1


def test_warning_and_rebuilt_are_printed(env, monkeypatch, capsys):
    real_confirm, real_prepare = (
        epic_runner.epic_node.confirm,
        epic_runner.epic_node.prepare,
    )

    def confirm(*a, **k):
        out = real_confirm(*a, **k)
        return (
            {**out, "warning": "stopped early"} if out["status"] == "complete" else out
        )

    def prepare(*a, **k):
        out = real_prepare(*a, **k)
        rebuilt = {"branch": "631-slug", "tip": "abc123", "restore": "git branch x"}
        return {**out, "rebuilt": rebuilt}

    monkeypatch.setattr(epic_runner.epic_node, "confirm", confirm)
    monkeypatch.setattr(epic_runner.epic_node, "prepare", prepare)
    go(Fake())
    err = capsys.readouterr().err
    assert "warning: stopped early" in err
    assert "abc123" in err


def test_no_pr_node_mid_stack_passes_previous_branch_as_base(env):
    write_plan(order=[631, 632, 633])
    epic_state.init(CTX, 621, [631, 632, 633])
    epic_state.mark_complete(CTX, 621, 631, "631-slug", "https://x/pull/631")
    epic_state.mark_complete(CTX, 621, 632, "631-slug", "")
    fake = Fake()
    go(fake)
    (only,) = fake.runs()
    assert only[only.index("--base") + 1] == "631-slug"


def test_watch_says_no_pr(env, capsys):
    epic_state.init(CTX, 621, [631])
    epic_state.mark_complete(CTX, 621, 631, "b", "")
    epic_runner._watch(621, deps(Fake()), lambda s: None)
    assert "node #631 done (no PR)" in capsys.readouterr().out


def test_status_reports_halt_result_before_any_node(env):
    fake = Fake(porcelain=" M a.py\n")
    result, _ = go(fake)
    assert result["reason"] == "prepare"
    got = epic_runner.status(621, deps=deps(fake))
    assert got["result"]["status"] == "halted"
    assert got["result"]["message"].startswith("Halt: working tree is not clean")


def test_link_keeps_draft_prs_as_drafts():
    calls: list[list[str]] = []

    def sh(cmd):
        calls.append(cmd)
        # GitHub reports a draft PR's state as OPEN.
        return "OPEN\n" if cmd[:3] == ["gh", "pr", "view"] else "github/gh-stack"

    assert epic_runner._link([_pr(1), _pr(2)], sh) == "Stack link: linked"
    assert calls[-1] == ["gh", "stack", "link", "--base", "main", _pr(1), _pr(2)]
    assert not any(c[:3] == ["gh", "pr", "ready"] for c in calls)
