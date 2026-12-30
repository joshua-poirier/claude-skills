import json
import os
import subprocess
import time
from pathlib import Path

import pytest
from integrate_batch import integrate, main


def _git(cwd, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def _commit(clone, branch, files, msg):
    _git(clone, "checkout", "-q", "-B", branch, "main")
    for name, text in files.items():
        (clone / name).write_text(text)
    _git(clone, "add", "-A")
    _git(clone, "commit", "-q", "-m", msg)
    _git(clone, "push", "-q", "-f", "origin", branch)


def _oid(clone, branch):
    return subprocess.run(
        ["git", "rev-parse", branch], cwd=clone, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def clone(tmp_path, monkeypatch):
    monkeypatch.delenv("HOME", raising=False)
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    origin = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True
    )
    work = tmp_path / "work"
    subprocess.run(
        ["git", "clone", "-q", str(origin), str(work)], check=True, capture_output=True
    )
    (work / "Makefile").write_text("lint:\n\ttrue\ntest:\n\ttrue\n")
    (work / "shared.txt").write_text("base\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "base")
    _git(work, "branch", "-M", "main")
    _git(work, "push", "-q", "origin", "main")
    _commit(work, "pr1", {"a.py": "a\n", "shared.txt": "one\n"}, "pr1")
    _commit(work, "pr2", {"b.py": "b\n"}, "pr2")
    _commit(work, "pr3", {"shared.txt": "three\n"}, "pr3")
    _git(work, "checkout", "-q", "main")
    return work


class Fake:
    def __init__(self, clone, prs, make=None, pytest_out=None):
        self.clone = clone
        self.prs = prs
        self.make = make or {}
        self.pytest_out = pytest_out or (lambda cwd: (0, ""))
        self.envs = []
        self.worktrees = []

    def __call__(self, cmd, cwd, env, timeout):
        if cmd[0] == "gh":
            n = int(cmd[3])
            info = self.prs.get(n)
            if info is None:
                return subprocess.CompletedProcess(cmd, 1, "", "not found")
            return subprocess.CompletedProcess(cmd, 0, json.dumps(info), "")
        if cmd[0] == "make":
            self.envs.append(env)
            self.worktrees.append(Path(cwd))
            result = self.make[cmd[-1]]
            if cmd[-1] == "lint" and Path(cwd).name == "baseline-lint":
                result = self.make.get("lint-baseline", (0, ""))
            if isinstance(result, Exception):
                raise result
            return subprocess.CompletedProcess(cmd, result[0], result[1], "")
        if "pytest" in cmd:
            code, out = self.pytest_out(Path(cwd))
            return subprocess.CompletedProcess(cmd, code, out, "")
        return subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout
        )


def _pr(clone, n, branch, **extra):
    return {
        "headRefName": branch,
        "headRefOid": _oid(clone, branch),
        "url": f"https://x/pull/{n}",
        "isCrossRepository": False,
        **extra,
    }


def test_merges_and_reports_conflicts_skips(clone):
    prs = {
        1: _pr(clone, 1, "pr1"),
        2: _pr(clone, 2, "pr2"),
        3: _pr(clone, 3, "pr3"),
        5: _pr(clone, 5, "pr1", isCrossRepository=True),
    }
    fake = Fake(clone, prs, {"lint": (0, ""), "test": (0, "")})
    rep = integrate("main", [1, 2, 3, 4, 5], fake, clone)
    assert rep["merged"] == ["https://x/pull/1", "https://x/pull/2"]
    assert rep["conflicts"] == ["https://x/pull/3"]
    assert any(s.startswith("4: skipped") for s in rep["skipped"])
    assert "5: skipped (fork)" in rep["skipped"]
    assert rep["lint"]["status"] == "pass" and rep["test"]["status"] == "pass"


def test_env_stripped_logs_kept_worktrees_removed(clone, monkeypatch):
    for k in ("GH_TOKEN", "GITHUB_TOKEN", "SSH_AUTH_SOCK"):
        monkeypatch.setenv(k, "secret")
    fake = Fake(
        clone, {1: _pr(clone, 1, "pr1")}, {"lint": (0, "ok"), "test": (0, "ok")}
    )
    rep = integrate("main", [1], fake, clone)
    assert all(
        k not in fake.envs[0] for k in ("GH_TOKEN", "GITHUB_TOKEN", "SSH_AUTH_SOCK")
    )
    assert "UV_CACHE_DIR" in fake.envs[0]
    assert (Path(rep["logs"]) / "lint.log").read_text() == "ok"
    assert not fake.worktrees[0].exists()


def test_nothing_to_integrate_skips_make(clone):
    fake = Fake(clone, {})
    rep = integrate("main", [9], fake, clone)
    assert rep["note"] == "nothing to integrate" and fake.envs == []


def test_worktrees_removed_when_step_raises(clone):
    fake = Fake(
        clone,
        {1: _pr(clone, 1, "pr1")},
        {"lint": RuntimeError("boom"), "test": (0, "")},
    )
    with pytest.raises(RuntimeError):
        integrate("main", [1], fake, clone)
    assert not fake.worktrees[0].exists()


def test_timeout_reported(clone):
    exc = subprocess.TimeoutExpired("make", 1)
    fake = Fake(clone, {1: _pr(clone, 1, "pr1")}, {"lint": exc, "test": exc})
    rep = integrate("main", [1], fake, clone)
    assert rep["lint"]["status"] == "timed out" and rep["test"]["status"] == "timed out"


def test_lint_failures_map_to_touching_prs(clone):
    prs = {1: _pr(clone, 1, "pr1"), 2: _pr(clone, 2, "pr2")}
    lint = "b.py:1:1: E1 bad\nother.py:3:1: E2 bad\n"
    fake = Fake(clone, prs, {"lint": (1, lint), "test": (0, "")})
    rep = integrate("main", [1, 2], fake, clone)
    assert rep["lint"]["failures"] == [
        {"location": "b.py", "prs": ["https://x/pull/2"]},
        {"location": "other.py", "interaction": True},
    ]


def test_lint_tail_kept_when_some_failures_have_no_location(clone):
    prs = {2: _pr(clone, 2, "pr2")}
    lint = "b.py:1:1: E1 bad\nWould reformat: c.py\n"
    rep = integrate(
        "main", [2], Fake(clone, prs, {"lint": (1, lint), "test": (0, "")}), clone
    )
    assert "Would reformat: c.py" in rep["lint"]["tail"]


def test_lint_failures_present_on_default_are_baseline(clone):
    prs = {1: _pr(clone, 1, "pr1"), 2: _pr(clone, 2, "pr2")}
    lint = "b.py:1:1: E1 bad\nother.py:3:1: E2 bad\n"
    make = {
        "lint": (1, lint),
        "lint-baseline": (1, "other.py:3:1: E2 bad\n"),
        "test": (0, ""),
    }
    rep = integrate("main", [1, 2], Fake(clone, prs, make), clone)
    assert rep["lint"]["failures"] == [
        {"location": "b.py", "prs": ["https://x/pull/2"]},
        {"location": "other.py", "baseline": True},
    ]


def test_lint_in_file_a_pr_touches_is_blamed_even_if_baseline_fails_there(clone):
    prs = {2: _pr(clone, 2, "pr2")}
    make = {
        "lint": (1, "b.py:1:1: E1 bad\n"),
        "lint-baseline": (1, "b.py:9:1: E9 old\n"),
        "test": (0, ""),
    }
    rep = integrate("main", [2], Fake(clone, prs, make), clone)
    assert rep["lint"]["failures"] == [
        {"location": "b.py", "prs": ["https://x/pull/2"]}
    ]


def test_lint_already_on_default_in_touched_file_is_baseline(clone):
    prs = {2: _pr(clone, 2, "pr2")}
    make = {
        "lint": (1, "b.py:12:1: E9 old\n"),
        "lint-baseline": (1, "b.py:9:1: E9 old\n"),
        "test": (0, ""),
    }
    rep = integrate("main", [2], Fake(clone, prs, make), clone)
    assert rep["lint"]["failures"] == [{"location": "b.py", "baseline": True}]


def test_timed_out_baseline_lint_blames_no_file_as_baseline(clone):
    prs = {2: _pr(clone, 2, "pr2")}
    make = {
        "lint": (1, "other.py:1:1: E1 bad\n"),
        "lint-baseline": subprocess.TimeoutExpired("make", 1),
        "test": (0, ""),
    }
    rep = integrate("main", [2], Fake(clone, prs, make), clone)
    assert rep["lint"]["failures"] == [{"location": "other.py", "interaction": True}]


def test_timeout_kills_process_group(tmp_path):
    from integrate_batch import _run

    pidfile = tmp_path / "pid"
    cmd = ["sh", "-c", f"sleep 30 & echo $! > {pidfile}; wait"]
    with pytest.raises(subprocess.TimeoutExpired):
        _run(cmd, tmp_path, None, 1)
    pid = int(pidfile.read_text())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    raise AssertionError("grandchild survived")


def test_sigterm_kills_active_groups_and_exits_143(tmp_path):
    import integrate_batch

    proc = subprocess.Popen(["sleep", "30"], start_new_session=True)
    integrate_batch._ACTIVE.add(proc)
    try:
        with pytest.raises(SystemExit) as exc:
            integrate_batch._on_sigterm()
        assert exc.value.code == 143
        assert proc.wait(timeout=5) == -9
    finally:
        integrate_batch._ACTIVE.discard(proc)


def test_run_discards_finished_process_from_active(tmp_path):
    import integrate_batch

    integrate_batch._run(["true"], tmp_path, None, 5)
    assert not integrate_batch._ACTIVE


def test_worktrees_removed_when_step_raises_oserror(clone):
    prs = {1: _pr(clone, 1, "pr1")}
    fake = Fake(clone, prs, {"lint": OSError("no make"), "test": (0, "")})
    with pytest.raises(OSError):
        integrate("main", [1], fake, clone)
    assert not list((clone / ".context/tmp").glob("integration-*/merged"))


def test_test_attribution_order(clone):
    prs = {1: _pr(clone, 1, "pr1"), 2: _pr(clone, 2, "pr2")}
    out = "FAILED t.py::base\nFAILED t.py::one\nERROR t.py::inter - x\n"

    def pytest_out(cwd):
        name = cwd.name
        if name == "baseline":
            return 1, "FAILED t.py::base\n"
        if name == "pr-1":
            return 1, "FAILED t.py::one\n"
        return 0, ""

    fake = Fake(clone, prs, {"lint": (0, ""), "test": (1, out)}, pytest_out)
    rep = integrate("main", [1, 2], fake, clone)
    assert rep["test"]["failures"] == [
        {"test": "t.py::base", "baseline": True},
        {"test": "t.py::one", "prs": ["https://x/pull/1"]},
        {"test": "t.py::inter", "interaction": True},
    ]


def test_no_ids_parsed_and_overflow(clone):
    prs = {1: _pr(clone, 1, "pr1")}
    fake = Fake(clone, prs, {"lint": (0, ""), "test": (1, "boom\n")})
    rep = integrate("main", [1], fake, clone)
    assert rep["test"]["note"] == "no test ids parsed" and "boom" in rep["test"]["tail"]

    many = "".join(f"FAILED t.py::t{i}\n" for i in range(52))
    fake = Fake(clone, prs, {"lint": (0, ""), "test": (1, many)})
    rep = integrate("main", [1], fake, clone)
    assert rep["test"]["failures"][-1] == {"test": "t.py::t51", "not attributed": True}
    assert len(rep["test"]["failures"]) == 52


def test_stale_dirs_pruned(clone):
    stale = clone / ".context/tmp/integration-old"
    stale.mkdir(parents=True)
    os.utime(stale, (1, 1))
    integrate("main", [], Fake(clone, {}), clone)
    assert not stale.exists()


def test_usage_errors():
    with pytest.raises(SystemExit) as e:
        main(["--default", "-x", "--prs", "1"])
    assert e.value.code == 2
    with pytest.raises(SystemExit) as e:
        main(["--default", "main", "--prs", "0"])
    assert e.value.code == 2


def test_invalid_head_ref_name_skipped(clone):
    prs = {6: _pr(clone, 6, "pr1", headRefName="--upload-pack=x")}
    rep = integrate("main", [6], Fake(clone, prs), clone)
    assert "6: skipped (invalid branch name)" in rep["skipped"]
    assert rep["note"] == "nothing to integrate"


def test_attribution_skipped_when_pytest_times_out(clone):
    class TimingOut(Fake):
        def __call__(self, cmd, cwd, env, timeout):
            if "pytest" in cmd:
                raise subprocess.TimeoutExpired(cmd, 1)
            return super().__call__(cmd, cwd, env, timeout)

    out = "FAILED t.py::one\n"
    fake = TimingOut(
        clone, {1: _pr(clone, 1, "pr1")}, {"lint": (0, ""), "test": (1, out)}
    )
    rep = integrate("main", [1], fake, clone)
    assert rep["test"]["failures"] == []
    assert "timed out" in rep["test"]["note"]


def test_ids_absent_at_a_ref_are_dropped_and_rerun(clone):
    out = "FAILED t.py::old\nFAILED t.py::new\n"
    calls = []

    def pytest_out(cwd):
        calls.append(cwd.name)
        if cwd.name == "baseline":
            if calls.count("baseline") == 1:
                return 4, "ERROR: not found: /w/baseline/t.py::new\n(no match)\n"
            return 1, "FAILED t.py::old\n"
        return 1, out

    fake = Fake(
        clone,
        {1: _pr(clone, 1, "pr1")},
        {"lint": (0, ""), "test": (1, out)},
        pytest_out,
    )
    rep = integrate("main", [1], fake, clone)
    assert rep["test"]["failures"] == [
        {"test": "t.py::old", "baseline": True},
        {"test": "t.py::new", "prs": ["https://x/pull/1"]},
    ]


def test_parametrized_ids_keep_spaces(clone):
    out = "FAILED t.py::test[a b] - AssertionError\n"
    fake = Fake(
        clone,
        {1: _pr(clone, 1, "pr1")},
        {"lint": (0, ""), "test": (1, out)},
        lambda cwd: (1, out) if cwd.name != "baseline" else (0, ""),
    )
    rep = integrate("main", [1], fake, clone)
    assert rep["test"]["failures"] == [
        {"test": "t.py::test[a b]", "prs": ["https://x/pull/1"]}
    ]


def test_main_reports_error_without_traceback(monkeypatch, capsys):
    def boom(*_):
        raise RuntimeError("fetch failed: x")

    monkeypatch.setattr("integrate_batch.integrate", boom)
    assert main(["--default", "main", "--prs", "1"]) == 1
    assert "fetch failed" in capsys.readouterr().err


def test_lint_paths_normalised_and_lint_failure_keeps_attribution(clone):
    prs = {2: _pr(clone, 2, "pr2")}

    class AbsLint(Fake):
        def __call__(self, cmd, cwd, env, timeout):
            if cmd[-1] == "lint":
                out = "./other.py:2:1: typo\n"
                if Path(cwd).name != "baseline-lint":
                    out = f"  {cwd}/b.py:1:5 - error: x\n" + out
                return subprocess.CompletedProcess(cmd, 1, out, "")
            return super().__call__(cmd, cwd, env, timeout)

    pytest_out = lambda cwd: (1, "FAILED t.py::x\n") if cwd.name == "pr-2" else (0, "")  # noqa: E731
    fake = AbsLint(clone, prs, {"test": (1, "FAILED t.py::x\n")}, pytest_out)
    rep = integrate("main", [2], fake, clone)
    assert rep["lint"]["failures"] == [
        {"location": "b.py", "prs": ["https://x/pull/2"]},
        {"location": "other.py", "baseline": True},
    ]
    assert rep["test"]["failures"] == [{"test": "t.py::x", "prs": ["https://x/pull/2"]}]


def test_budget_caps_step_timeouts(clone):
    fake = Fake(clone, {1: _pr(clone, 1, "pr1")}, {"lint": (0, ""), "test": (0, "")})
    rep = integrate("main", [1], fake, clone, budget=0)
    assert rep["lint"]["status"] == "timed out" and rep["test"]["status"] == "timed out"
    assert "budget" in rep["budget"]


def test_sigterm_prints_partial_report(capsys):
    import integrate_batch

    integrate_batch._REPORT = {"merged": ["u"], "lint": None}
    try:
        with pytest.raises(SystemExit):
            integrate_batch._on_sigterm()
    finally:
        integrate_batch._REPORT = {}
    out = json.loads(capsys.readouterr().out)
    assert out["merged"] == ["u"] and "partial" in out["note"]
