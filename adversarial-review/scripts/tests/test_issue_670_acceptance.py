import subprocess  # nosec B404
from pathlib import Path
from typing import Any

import build_context
import extract_acceptance_criteria
import pytest


def _git(repo: Path, *args: str) -> None:
    subprocess.run(  # nosec B603 B607
        ["git", "-C", str(repo), *args], check=True, capture_output=True
    )


def _commit(repo: Path, message: str) -> None:
    _git(
        repo,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "commit",
        "--allow-empty",
        "-q",
        "-m",
        message,
    )


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _git(tmp_path, "init", "-q", "-b", "main")
    _commit(tmp_path, "feat: earlier merged work\n\nCloses #581")
    _git(tmp_path, "branch", "base")
    _git(tmp_path, "checkout", "-q", "-b", "work")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        extract_acceptance_criteria,
        "get_acceptance_criteria",
        lambda n: [f"criteria-{n}"],  # pyright: ignore[reportUnknownLambdaType]
    )
    return tmp_path


def _criteria(base_ref: str) -> Any:
    context: dict[str, Any] = {"diff_payload": {"files": []}}
    vars(build_context)["_enrich"](
        context, "", {"conventions": {"docs": []}}, ".", "apply", base_ref, []
    )
    return context["diff_payload"].get("acceptance_criteria")


def test_reference_only_in_pre_base_commit_is_ignored(repo: Path) -> None:
    """Criterion: a commit before the base that references an issue does not
    supply `acceptance_criteria`."""
    _commit(repo, "fix: unrelated message")
    assert _criteria("base") is None


def test_reference_after_base_is_found(repo: Path) -> None:
    """Criterion: a reference in a commit after the base is still found."""
    _commit(repo, "fix: work\n\nRefs #7")
    assert _criteria("base") == ["criteria-7"]
