from types import SimpleNamespace

import pickup_runner


def _ctx(tmp_path, untracked):
    cwd = tmp_path / "repo"
    cwd.mkdir(exist_ok=True)
    run_dir = tmp_path / "run"
    proc = SimpleNamespace(returncode=0, stdout="\0".join(untracked) + "\0")
    return SimpleNamespace(cwd=cwd, run_dir=run_dir, run_shell=lambda argv: proc)


def test_ac1_new_untracked_files_move_into_runner(tmp_path):
    ctx = _ctx(tmp_path, ["old.txt", "scratch.py"])
    (ctx.cwd / "old.txt").write_text("keep")
    (ctx.cwd / "scratch.py").write_text("tmp")

    moved, stuck = pickup_runner._shelve_scratch(ctx, "persistence", ["old.txt"])

    assert moved == ["scratch.py"]
    assert stuck == []
    assert not (ctx.cwd / "scratch.py").exists()
    assert (ctx.cwd / "old.txt").exists()
    dest = ctx.run_dir / "runner" / "scratch" / "persistence" / "scratch.py"
    assert dest.read_text() == "tmp"


def test_ac1_name_collision_keeps_earlier_file(tmp_path):
    ctx = _ctx(tmp_path, ["a.txt"])
    (ctx.cwd / "a.txt").write_text("new")
    earlier = ctx.run_dir / "runner" / "scratch" / "acceptance" / "a.txt"
    earlier.parent.mkdir(parents=True)
    earlier.write_text("earlier")

    moved, _ = pickup_runner._shelve_scratch(ctx, "acceptance", [])

    assert moved == ["a.txt"]
    assert earlier.read_text() == "earlier"
