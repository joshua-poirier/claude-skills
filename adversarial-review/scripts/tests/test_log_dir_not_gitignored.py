"""Acceptance test: the durable log dir must NOT be caught by the entry-point's
gitignore guard, which appends '.adversarial-review/' to .gitignore.

gitignore treats '.' literally (not as a regex wildcard), so the pattern
'.adversarial-review/' matches only a directory literally named
'.adversarial-review' — never 'adversarial-review-log/'.
"""

import os
import pathlib
import subprocess  # nosec B404


def _git(args: list[str], cwd: pathlib.Path) -> subprocess.CompletedProcess[str]:
    # core.excludesFile=os.devnull keeps the test hermetic: git check-ignore
    # otherwise consults the user's global ignore file, so a global pattern
    # like '*.json' or '*-log/' could flip this test's result by machine.
    return subprocess.run(  # nosec B603 B607
        ["git", "-c", f"core.excludesFile={os.devnull}", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def test_log_dir_not_ignored_by_guard(tmp_path: pathlib.Path) -> None:
    init = _git(["init"], tmp_path)
    assert init.returncode == 0, f"git init failed: {init.stderr!r}"
    # Reproduce exactly what the entry-point appends.
    (tmp_path / ".gitignore").write_text(".adversarial-review/\n")

    # check-ignore exits 0 when the path IS ignored, 1 when it is NOT.
    result = _git(
        ["check-ignore", "adversarial-review-log/20260604T143022.json"],
        tmp_path,
    )
    assert result.returncode == 1, (
        "adversarial-review-log/ must NOT be gitignored by the guard, but "
        f"git check-ignore reported it ignored: {result.stdout!r}"
    )


def test_working_dir_is_still_ignored(tmp_path: pathlib.Path) -> None:
    # Sanity: the guard SHOULD still ignore the ephemeral working dir.
    init = _git(["init"], tmp_path)
    assert init.returncode == 0, f"git init failed: {init.stderr!r}"
    (tmp_path / ".gitignore").write_text(".adversarial-review/\n")
    result = _git(
        ["check-ignore", ".adversarial-review/run.json"],
        tmp_path,
    )
    assert result.returncode == 0
