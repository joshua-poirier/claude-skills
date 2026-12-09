"""Acceptance tests for #631 (epic_runner.py node loop)."""

import json
import os
from pathlib import Path

import drift_check
import epic_node
import epic_runner
import epic_state
import pytest
from epic_runner import Deps

CTX = ".context/epic-pickup"
RUNS = Path(".context/runs")
LOCK = Path(CTX) / "epic-621.lock"


class Fake:
    def __init__(self):
        self.preflight = {
            "ok": True,
            "usage_verdict": "ok",
            "max_run_minutes": 600,
        }
        self.results = {}
        self.phase6 = "success"
        self.timed_out = False
        self.argvs = []
        self.calls = []
        self.drift_calls = []
        self.current = ""
        self.porcelain = ""
        self.n = 0

    def launch(self, argv, timeout_s, log_dir):
        self.argvs.append(argv)
        cmd = argv[2]
        if cmd == "preflight":
            out = self.preflight
        elif cmd == "status":
            out = {"state": "done", "usage_verdict": "ok"}
        elif self.timed_out:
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
            write_run(run_dir, state, self.phase6)
        return {"code": 0, "stdout": json.dumps(out) + "\n", "timed_out": False}

    def shell(self, cmd):
        self.calls.append(cmd)
        if cmd[:3] == ["git", "status", "--porcelain"]:
            return self.porcelain
        if cmd[:3] == ["git", "branch", "--show-current"]:
            return self.current + "\n"
        if cmd[:2] == ["git", "checkout"] and "--detach" not in cmd:
            self.current = cmd[-1]
        if cmd[:3] == ["gh", "pr", "view"]:
            return f"https://github.com/o/r/pull/{cmd[3].split('-')[0]}\n"
        if cmd[:3] == ["gh", "issue", "develop"] and "--list" in cmd:
            return f"{cmd[3]}-slug\n"
        return ""

    def drift(self, cmd):
        self.drift_calls.append(cmd)
        return 0, ""

    def runs(self):
        return [a for a in self.argvs if a[2] == "run"]


def write_run(run_dir, state, phase6="success"):
    run_dir.mkdir(parents=True, exist_ok=True)
    record = {
        "runner": {"state": state},
        "phase_state": {"phase6": phase6},
        "loop_review": {"outcome": "converged"},
    }
    (run_dir / "run.json").write_text(json.dumps(record))


def write_plan(**fields):
    plan = {"epic": 621, "repo": "o/r", "order": [631, 632], **fields}
    Path("plan.json").write_text(json.dumps(plan))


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


def go(fake):
    deps = Deps(
        run_shell=fake.shell,
        drift_run=fake.drift,
        launch=fake.launch,
        skill_glob=str(Path.cwd() / "tp/*/skills/ticket-pickup/SKILL.md"),
    )
    return epic_runner.run(
        "plan.json", node_timeout=None, session_limit=25, weekly_limit=5, deps=deps
    )


def init_state(order=(631, 632), completed=()):
    epic_state.init(CTX, 621, list(order))
    for t in completed:
        epic_state.mark_complete(CTX, 621, t, f"{t}-slug", f"https://x/pull/{t}")


def base_of(argv):
    return argv[argv.index("--base") + 1]


def test_fresh_run(env):
    # Resume tests cover: fresh run
    fake = Fake()
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    assert set(epic_state.load(CTX, 621)["completed"]) == {"631", "632"}
    first, second = fake.runs()
    assert base_of(first) == "origin/main"
    assert base_of(second) == "631-slug"


def test_k_completed_drift_runs_and_base_is_previous_branch(env):
    # k nodes completed (drift check runs, next base is previous branch)
    init_state(completed=[631])
    fake = Fake()
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    assert fake.drift_calls
    (only,) = fake.runs()
    assert base_of(only) == "631-slug"


def test_order_changed_halts(env):
    # order changed, halting
    init_state(order=(632, 631))
    fake = Fake()
    result, code = go(fake)
    assert (result["reason"], code) == ("order-changed", 1)
    assert fake.argvs == []
    assert not LOCK.exists()


def test_finished_unrecorded_node_confirms_without_rerun(env):
    # finished-but-unrecorded node confirms without re-running
    write_plan(order=[631])
    init_state(order=[631])
    (Path(CTX) / "baseline-631").write_text("")
    write_run(RUNS / "20261208T000000Z-ticket-631-9", "done")
    fake = Fake()
    fake.current = "631-slug"
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    assert fake.runs() == []
    assert "631" in epic_state.load(CTX, 621)["completed"]


def test_mid_ticket_halt_resumed_with_run_id(env):
    # mid-ticket halt resumed with `--run-id`
    write_plan(order=[631])
    init_state(order=[631])
    old = RUNS / "20261207T000000Z-ticket-631-8"
    old.mkdir(parents=True)
    (Path(CTX) / "baseline-631").write_text(str(old))
    write_run(RUNS / "20261208T000000Z-ticket-631-9", "halted")
    fake = Fake()
    fake.current = "631-slug"
    fake.porcelain = " M a.py\n"
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    (argv,) = fake.runs()
    assert argv[argv.index("--run-id") + 1] == "20261208T000000Z-ticket-631-9"
    assert "--new" not in argv


def test_failed_node_halts_without_marking(env):
    # failed node halts without marking
    fake = Fake()
    fake.phase6 = "failure"
    result, code = go(fake)
    assert (result["reason"], code) == ("confirm:node-failed", 1)
    assert epic_state.load(CTX, 621)["completed"] == {}
    assert not LOCK.exists()


def test_stale_lock_reclaimed(env, monkeypatch):
    # stale lock reclaimed
    LOCK.mkdir(parents=True)
    (LOCK / "info").write_text("pid=999999\nstarted=x\n")
    monkeypatch.setattr(epic_runner, "_alive", lambda pid: False)
    result, code = go(Fake())
    assert (result["status"], code) == ("done", 0)
    assert not LOCK.exists()


def test_live_lock_refused(env):
    # live lock refused
    LOCK.mkdir(parents=True)
    (LOCK / "info").write_text(f"pid={os.getpid()}\nstarted=x\n")
    fake = Fake()
    result, code = go(fake)
    assert (result["reason"], code) == ("lock-held", 1)
    assert fake.argvs == []
    assert LOCK.exists()


def test_all_complete_goes_straight_to_finish(env):
    # all complete goes straight to finish
    init_state(completed=[631, 632])
    fake = Fake()
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    assert fake.argvs == []


def test_node_timeout_halts_and_releases_lock(env):
    # node timeout kills the group and releases the lock (halt and release only)
    fake = Fake()
    fake.timed_out = True
    result, code = go(fake)
    assert (result["reason"], code) == ("timeout", 1)
    assert not LOCK.exists()


def test_low_usage_halts_before_prepare(env):
    # `low-usage` halts before `prepare`
    fake = Fake()
    fake.preflight["usage_verdict"] = "low"
    result, code = go(fake)
    assert result["reason"] == "low-usage"
    assert ["git", "status", "--porcelain"] not in fake.calls
    assert fake.runs() == []


def test_unknown_usage_continues_with_log_line(env, capsys):
    # unknown usage continues with a log line
    fake = Fake()
    fake.preflight["usage_verdict"] = "unknown"
    result, code = go(fake)
    assert (result["status"], code) == ("done", 0)
    assert "no usage reading" in capsys.readouterr().err


def test_preflight_denial_halts_before_any_node(env):
    # preflight denial halts before any node
    fake = Fake()
    fake.preflight.update(ok=False, message="Bash(git:*) is denied")
    result, code = go(fake)
    assert result["reason"] == "preflight"
    assert fake.runs() == []


@pytest.mark.parametrize("fields", [{"order": ["631"]}, {"order": [631, 631]}])
def test_invalid_plan_halts_before_lock(env, fields):
    # invalid plan halts before the lock
    write_plan(**fields)
    fake = Fake()
    result, code = go(fake)
    assert (result["reason"], code) == ("invalid-plan", 1)
    assert not Path(CTX).exists()
    assert fake.argvs == []


def test_usage_exhausted_halts_resumably_then_resumes_run_id(env):
    # `usage-exhausted` halts resumably and the next run resumes that run id
    write_plan(order=[631])
    fake = Fake()
    fake.results[631] = {"status": "halted", "halt_reason": "usage-exhausted"}
    result, code = go(fake)
    assert (result["reason"], code) == ("usage-exhausted", 3)
    assert epic_state.load(CTX, 621)["completed"] == {}
    assert not LOCK.exists()

    fake.results.clear()
    fake.argvs.clear()
    fake.porcelain = " M a.py\n"
    result, code = go(fake)
    assert result["status"] == "done"
    argv = fake.runs()[0]
    assert argv[argv.index("--run-id") + 1] == "20261209T000001Z-ticket-631-1"


def test_prerequisite_missing_halts(env):
    # Prerequisite halt: epic_node.py / drift_check.py provide what the loop needs
    for name in ("lock", "unlock", "prepare", "baseline", "confirm", "capability"):
        assert callable(getattr(epic_node, name))
    assert callable(drift_check.check)
    (env / "tp/1.0/scripts/pickup_runner.py").write_text("run only\n")
    fake = Fake()
    result, code = go(fake)
    assert (result["reason"], code) == ("capability", 1)
    assert fake.argvs == []
