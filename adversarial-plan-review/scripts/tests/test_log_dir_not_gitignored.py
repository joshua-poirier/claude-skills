"""Acceptance test: the durable plan-review log dir must NOT be caught by the
entry-point's gitignore guard, which appends '.adversarial-plan-review/' to
.gitignore.

gitignore treats '.' literally, so '.adversarial-plan-review/' matches only a
directory literally named '.adversarial-plan-review' — never
'adversarial-plan-review-log/'.
"""

import pathlib
import subprocess  # nosec B404


def _git(args: list[str], cwd: pathlib.Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # nosec B603 B607
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def test_log_dir_not_ignored_by_guard(tmp_path: pathlib.Path) -> None:
    _git(["init"], tmp_path)
    # Reproduce exactly what the entry-point appends.
    (tmp_path / ".gitignore").write_text(".adversarial-plan-review/\n")
    result = _git(
        ["check-ignore", "adversarial-plan-review-log/20260604T143022.json"],
        tmp_path,
    )
    assert result.returncode == 1, (
        "adversarial-plan-review-log/ must NOT be gitignored by the guard, but "
        f"git check-ignore reported it ignored: {result.stdout!r}"
    )


def test_working_dir_is_still_ignored(tmp_path: pathlib.Path) -> None:
    _git(["init"], tmp_path)
    (tmp_path / ".gitignore").write_text(".adversarial-plan-review/\n")
    result = _git(
        ["check-ignore", ".adversarial-plan-review/run.json"],
        tmp_path,
    )
    assert result.returncode == 0
