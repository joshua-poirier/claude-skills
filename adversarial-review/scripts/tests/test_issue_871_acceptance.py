import json
from pathlib import Path
from typing import Any

import build_context
import pytest
from check_deletion_integrity import check_deletion_integrity

_IDENT = ["-c", "user.name=t", "-c", "user.email=t@example.com"]


def _commit(message: str) -> None:
    build_context._git(["add", "-A"])
    build_context._git([*_IDENT, "-c", "commit.gpgsign=false", "commit", "-m", message])


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.chdir(root)
    build_context._git(["init", "-q", "-b", "main"])
    (root / "shared.txt").write_text("one\n")
    _commit("base")
    build_context._git(["checkout", "-q", "-b", "feature"])
    (root / "mine.txt").write_text("mine\n")
    _commit("feature work")
    build_context._git(["checkout", "-q", "main"])
    (root / "landed_on_base.txt").write_text("late\n")
    _commit("base moves on")
    build_context._git(["checkout", "-q", "feature"])
    run = root / ".run"
    run.mkdir()
    (run / "run.json").write_text(json.dumps({"base_ref": "main", "current_round": 1}))
    monkeypatch.setitem(vars(build_context), "_enrich", lambda *a, **k: {})
    return root


def _paths(root: Path) -> set[str]:
    context: dict[str, Any] | None = build_context.build(str(root), str(root / ".run"))[
        1
    ]
    assert context is not None
    return {f["path"] for f in context["diff_payload"]["files"]}


def test_ac1_base_commit_after_branch_point_not_in_payload(repo: Path) -> None:
    paths = _paths(repo)

    assert "mine.txt" in paths
    assert "landed_on_base.txt" not in paths


def test_ac2_uncommitted_changes_stay_in_payload(repo: Path) -> None:
    (repo / "shared.txt").write_text("edited\n")

    paths = _paths(repo)

    assert {"mine.txt", "shared.txt"} <= paths
    assert "landed_on_base.txt" not in paths


def test_ac3_deletion_gate_ignores_files_added_on_base(repo: Path) -> None:
    merge_base = build_context._git(["merge-base", "main", "HEAD"]).strip()

    assert check_deletion_integrity(merge_base) == []
