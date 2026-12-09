"""Regression guard for issue #499: a stacked epic can conflict with main
while every PR shows CLEAN (GitHub compares each PR only against its own
base). The check logic lives in `drift_check.py`; these tests run it against
a throwaway repo, and fake runners cover the paths git cannot easily produce."""

import json
import os
import pathlib
import re
import subprocess

import drift_check
import pytest


def _git_ok() -> bool:
    out = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout
    m = re.search(r"(\d+)\.(\d+)", out)
    return bool(m) and (int(m[1]), int(m[2])) >= (2, 38)


pytestmark = pytest.mark.skipif(not _git_ok(), reason="needs git >= 2.38")

ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}


def _git(cwd: pathlib.Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True)


def _commit(repo: pathlib.Path, name: str, text: str) -> None:
    (repo / name).write_text(text)
    _git(repo, "add", name)
    _git(repo, "commit", "-m", f"{name}={text}")


def _make_repo(tmp_path: pathlib.Path, with_origin: bool = True) -> pathlib.Path:
    repo = tmp_path / "work"
    _git(tmp_path, "init", "-b", "main", str(repo))
    _commit(repo, "a.txt", "base\n")
    _git(repo, "branch", "clean")  # forks before main moves, touches other file
    _commit(repo, "a.txt", "main side\n")
    _git(repo, "checkout", "-b", "clash", "HEAD~1")
    _commit(repo, "a.txt", "branch side\n")
    _git(repo, "checkout", "clean")
    _commit(repo, "b.txt", "other\n")
    _git(repo, "checkout", "main")
    if with_origin:
        _git(tmp_path, "init", "--bare", "-b", "main", str(tmp_path / "origin.git"))
        _git(repo, "remote", "add", "origin", str(tmp_path / "origin.git"))
        _git(repo, "push", "origin", "main", "clean", "clash")
    return repo


def _real_run(repo: pathlib.Path):
    def run(cmd: list[str]) -> tuple[int, str]:
        res = subprocess.run(
            cmd, cwd=repo, env=ENV, capture_output=True, text=True, timeout=60
        )
        return res.returncode, res.stdout

    return run


def _fake(merge_tree: tuple[int, str] = (0, ""), fetch: int = 0):
    calls: list[list[str]] = []

    def run(cmd: list[str]) -> tuple[int, str]:
        calls.append(cmd)
        if cmd[1] == "fetch":
            return fetch, ""
        if cmd[1] == "merge-tree":
            return merge_tree
        return 0, ""

    return run, calls


def _json_line(out: str) -> dict[str, int]:
    return json.loads(out.strip().splitlines()[-1])


def test_all_clean(tmp_path: pathlib.Path) -> None:
    lines, counts = drift_check.check(["clean"], _real_run(_make_repo(tmp_path)))
    assert lines[-1] == (
        "Drift: none — all 1 node branch(es) merge cleanly into origin/main."
    )
    assert counts == {"conflicts": 0, "failed": 0, "total": 1}


def test_conflict_lists_files(tmp_path: pathlib.Path) -> None:
    lines, counts = drift_check.check(
        ["clean", "clash"], _real_run(_make_repo(tmp_path))
    )
    assert lines[-4:] == [
        "drift: clash",
        "a.txt",
        "",
        "Drift: 1/2 node branch(es) conflict with origin/main (0 unchecked)",
    ]
    assert "drift: clean" not in lines
    assert counts == {"conflicts": 1, "failed": 0, "total": 2}


def test_branch_not_found(tmp_path: pathlib.Path) -> None:
    lines, _ = drift_check.check(["nope"], _real_run(_make_repo(tmp_path)))
    assert lines[0] == "check failed: nope (branch not found)"
    assert lines[-1] == "Drift: unknown — 1/1 check(s) failed"


def test_invalid_name(tmp_path: pathlib.Path) -> None:
    repo = _make_repo(tmp_path)
    real = _real_run(repo)
    calls: list[list[str]] = []

    def run(cmd: list[str]) -> tuple[int, str]:
        calls.append(cmd)
        return real(cmd)

    names = ["bad name", "-x", "$(touch pwned)", "ok\n"]
    lines, _ = drift_check.check(names, run)
    for n in names:
        assert f"check failed: {n} (invalid branch name)" in lines
    assert not any("merge-tree" in c for c in calls)
    assert not (repo / "pwned").exists()


def test_local_only_branch_is_checked(tmp_path: pathlib.Path) -> None:
    repo = _make_repo(tmp_path)
    _git(repo, "branch", "localonly", "clean")
    lines, counts = drift_check.check(["localonly"], _real_run(repo))
    assert lines[-1].startswith("Drift: none")
    assert counts["failed"] == 0


def test_no_origin_is_unknown(tmp_path: pathlib.Path) -> None:
    repo = _make_repo(tmp_path, with_origin=False)
    lines, _ = drift_check.check(["clean"], _real_run(repo))
    assert lines[-1] == "Drift: unknown — could not fetch origin"


def test_merge_tree_exit_128_is_check_failed() -> None:
    run, _ = _fake(merge_tree=(128, ""))
    lines, _ = drift_check.check(["b"], run)
    assert lines[0] == (
        "check failed: b (exit 128; needs git >= 2.38 and an existing branch)"
    )
    assert lines[-1] == "Drift: unknown — 1/1 check(s) failed"


def test_fetch_failure() -> None:
    run, calls = _fake(fetch=1)
    lines, _ = drift_check.check(["b"], run)
    assert lines == ["Drift: unknown — could not fetch origin"]
    assert len(calls) == 1


def test_main_prints_report_then_json_and_exits_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run, _ = _fake(merge_tree=(1, "tree\na.txt\n"))
    monkeypatch.setattr(drift_check, "_default_run", run)
    assert drift_check.main(["--branches", "a,b"]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert json.loads(out[-1]) == {"conflicts": 2, "failed": 0, "total": 2}
    assert out[-2].startswith("Drift:")


def test_main_runner_exception_exits_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen = {"merge": 0}

    def run(cmd: list[str]) -> tuple[int, str]:
        if cmd[1] == "merge-tree":
            seen["merge"] += 1
            if seen["merge"] == 1:
                return 1, "tree\na.txt\n"
            raise RuntimeError("boom")
        return 0, ""

    monkeypatch.setattr(drift_check, "_default_run", run)
    assert drift_check.main(["--branches", "a,b"]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out[0] == "drift: a"
    assert out[-2] == "Drift: unknown — RuntimeError: boom"
    assert _json_line("\n".join(out))["total"] == 2


def test_main_usage_error_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    assert drift_check.main([]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out[0] == "Drift: unknown — usage: --branches CSV required"
    assert out[-1] == '{"conflicts": 0, "failed": 0, "total": 0}'


def test_empty_branches_is_unknown_without_fetching() -> None:
    run, calls = _fake()
    lines, counts = drift_check.check([], run)
    assert lines == ["Drift: unknown — no branches to check"]
    assert counts == {"conflicts": 0, "failed": 0, "total": 0}
    assert calls == []


def test_main_empty_branches_prints_unknown(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert drift_check.main(["--branches", ""]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out == [
        "Drift: unknown — no branches to check",
        '{"conflicts": 0, "failed": 0, "total": 0}',
    ]


def test_conflict_without_blank_line() -> None:
    run, _ = _fake(merge_tree=(1, "tree\na.txt\nb.txt"))
    lines, _ = drift_check.check(["b"], run)
    assert lines[:3] == ["drift: b", "a.txt", "b.txt"]


def test_runner_timeout_rc_minus_one() -> None:
    run, _ = _fake(merge_tree=(-1, ""))
    lines, _ = drift_check.check(["b"], run)
    assert lines[0] == (
        "check failed: b (exit -1; needs git >= 2.38 and an existing branch)"
    )


def test_duplicate_branches_counted_twice() -> None:
    run, calls = _fake()
    _, counts = drift_check.check(["b", "b"], run)
    assert counts["total"] == 2
    assert sum(c[1] == "merge-tree" for c in calls) == 2


def test_blank_csv_items_dropped(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run, _ = _fake()
    monkeypatch.setattr(drift_check, "_default_run", run)
    drift_check.main(["--branches", "a,,b,"])
    assert _json_line(capsys.readouterr().out)["total"] == 2


@pytest.mark.parametrize("exc", [subprocess.TimeoutExpired(["git"], 1), OSError("x")])
def test_default_run_never_raises(monkeypatch: pytest.MonkeyPatch, exc) -> None:
    def boom(*args, **kwargs):
        raise exc

    monkeypatch.setattr(drift_check.subprocess, "run", boom)
    assert drift_check._default_run(["git", "fetch", "origin"]) == (-1, "")


def test_main_reads_sys_argv(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setattr(drift_check, "_default_run", lambda cmd: (1, ""))
    monkeypatch.setattr(drift_check.sys, "argv", ["drift_check.py", "--branches", "a"])
    assert drift_check.main() == 0
    out = capsys.readouterr().out.splitlines()
    assert out[-2] == "Drift: unknown — could not fetch origin"
    assert json.loads(out[-1]) == {"conflicts": 0, "failed": 0, "total": 0}
