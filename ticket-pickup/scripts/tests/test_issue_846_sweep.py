import subprocess
from types import SimpleNamespace

import pickup_runner
import pytest


def _ctx(tmp_path, untracked):
    cwd = tmp_path / "repo"
    cwd.mkdir(exist_ok=True)
    proc = SimpleNamespace(returncode=0, stdout="")

    def run_shell(argv):
        return SimpleNamespace(returncode=0, stdout="\0".join(untracked) + "\0")

    ctx = SimpleNamespace(
        cwd=cwd,
        run_dir=tmp_path / "run",
        run_shell=run_shell,
        inputs={"ticket": 1, "pr_base": "origin/main"},
    )
    ctx.run_dir.mkdir(exist_ok=True)
    return ctx, proc


def _scratch(ctx, step, name):
    return ctx.run_dir / "runner" / "scratch" / step / name


def test_swept_moves_file_created_inside_block(tmp_path):
    untracked: list[str] = []
    ctx, _ = _ctx(tmp_path, untracked)
    with pickup_runner._swept(ctx, "phase5_fixer"):
        untracked.append("t.py-E")
        (ctx.cwd / "t.py-E").write_text("x")
    assert not (ctx.cwd / "t.py-E").exists()
    assert _scratch(ctx, "phase5_fixer", "t.py-E").read_text() == "x"


def test_swept_keeps_file_untracked_before_block(tmp_path):
    ctx, _ = _ctx(tmp_path, ["old.txt"])
    (ctx.cwd / "old.txt").write_text("keep")
    with pickup_runner._swept(ctx, "implement"):
        pass
    assert (ctx.cwd / "old.txt").exists()


def test_swept_keeps_file_not_listed_untracked(tmp_path):
    untracked: list[str] = []
    ctx, _ = _ctx(tmp_path, untracked)
    with pickup_runner._swept(ctx, "phase5_fixer"):
        (ctx.cwd / "new.py").write_text("x")
    assert (ctx.cwd / "new.py").exists()


def test_swept_appends_note_to_existing_hint(tmp_path):
    untracked: list[str] = []
    ctx, _ = _ctx(tmp_path, untracked)
    with pytest.raises(pickup_runner.Halt) as exc:
        with pickup_runner._swept(ctx, "implement"):
            untracked.append("t.py-E")
            raise pickup_runner.Halt("x", hint="prior")
    assert exc.value.hint.startswith("prior; ")
    assert "t.py-E" in exc.value.hint


def test_swept_halt_without_new_files_keeps_hint(tmp_path):
    ctx, _ = _ctx(tmp_path, [])
    with pytest.raises(pickup_runner.Halt) as exc:
        with pickup_runner._swept(ctx, "implement"):
            raise pickup_runner.Halt("x", hint="prior")
    assert exc.value.hint == "prior"


def test_swept_leaves_files_when_block_raises(tmp_path):
    untracked: list[str] = []
    ctx, _ = _ctx(tmp_path, untracked)
    with pytest.raises(pickup_runner.Halt) as exc:
        with pickup_runner._swept(ctx, "implement"):
            untracked.append("t.py-E")
            (ctx.cwd / "t.py-E").write_text("x")
            raise pickup_runner.Halt("x")
    assert (ctx.cwd / "t.py-E").exists()
    assert "t.py-E" in (exc.value.hint or "")


def test_fixer_stray_leaves_clean_git_status(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    def run_shell(argv, **_):
        return subprocess.run(argv, cwd=repo, capture_output=True, text=True)

    def git(*a):
        run_shell(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a])

    git("init", "-q")
    (repo / "a.txt").write_text("a")
    git("add", "a.txt")
    git("commit", "-qm", "init")
    ctx = SimpleNamespace(cwd=repo, run_dir=tmp_path / "run", run_shell=run_shell)
    ctx.run_dir.mkdir()
    with pickup_runner._swept(ctx, "phase5_fixer"):
        (repo / "t.py-E").write_text("x")
        (repo / "new.py").write_text("y")
        git("add", "new.py")
    status = run_shell(["git", "status", "--porcelain", "--untracked-files=all"]).stdout
    assert status.strip() == "A  new.py"


def test_sweep_warning_names_moved_files(tmp_path, monkeypatch):
    untracked: list[str] = []
    ctx, _ = _ctx(tmp_path, untracked)
    notes: list[tuple[str, str]] = []
    monkeypatch.setattr(pickup_runner, "_note", lambda c, k, v: notes.append((k, v)))
    with pickup_runner._swept(ctx, "phase5_fixer"):
        untracked.append("t.py-E")
        (ctx.cwd / "t.py-E").write_text("x")
    assert any("t.py-E" in v for _, v in notes)


def test_implement_sweeps_stray_file(tmp_path, monkeypatch):
    untracked: list[str] = []
    ctx, _ = _ctx(tmp_path, untracked)
    monkeypatch.setattr(
        pickup_runner, "_read", lambda d: {"phase_state": {"phase3": None}}
    )
    monkeypatch.setattr(pickup_runner, "_current_branch", lambda c: "b")
    monkeypatch.setattr(pickup_runner, "_pr", lambda c, b: None)
    monkeypatch.setattr(pickup_runner, "_implement_output", lambda c: tmp_path / "o")
    monkeypatch.setattr(pickup_runner, "_prompt", lambda *a: "p")
    monkeypatch.setattr(pickup_runner, "_note", lambda *a: None)

    def fake_child(c, *a, **k):
        untracked.append("t.py-E")
        (c.cwd / "t.py-E").write_text("x")

    monkeypatch.setattr(pickup_runner, "run_child", fake_child)
    pickup_runner._implement(ctx)
    assert _scratch(ctx, "implement", "t.py-E").exists()
    assert not (ctx.cwd / "t.py-E").exists()


def test_fixer_step_sweeps_stray_file(tmp_path, monkeypatch):
    untracked: list[str] = []
    ctx, _ = _ctx(tmp_path, untracked)
    ctx.inputs = {"pr_base": "origin/main"}
    (ctx.run_dir / "runner").mkdir()
    monkeypatch.setattr(pickup_runner, "_review_valid", lambda p, *_: [{"x": 1}])
    monkeypatch.setattr(pickup_runner, "_head", lambda c: "sha")
    monkeypatch.setattr(pickup_runner, "_prompt", lambda *a: "p")
    monkeypatch.setattr(pickup_runner, "_note", lambda *a: None)
    monkeypatch.setattr(pickup_runner, "update_runner", lambda *a, **k: None)

    def fake_child(c, *a, **k):
        untracked.append("t.py-E")
        (c.cwd / "t.py-E").write_text("x")

    monkeypatch.setattr(pickup_runner, "run_child", fake_child)
    loop = {"tier": "t", "round": 1, "step": "fix", "head_sha": "sha"}
    pickup_runner._step(ctx, loop)
    assert _scratch(ctx, "phase5_fixer", "t.py-E").exists()
    assert not (ctx.cwd / "t.py-E").exists()
