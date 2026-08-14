import json
import pathlib
import subprocess
import sys

import pytest
from auto_commit import (
    _redact,
    auto_commit,
    commit_with_retry,
    has_staged_changes,
    push,
)


def test_redact_strips_userinfo_from_url():
    assert (
        _redact(
            "fatal: unable to access 'https://x-access-token:ghp_abc123@github.com/org/repo.git/'"
        )
        == "fatal: unable to access 'https://github.com/org/repo.git/'"
    )


def test_redact_leaves_url_without_userinfo_untouched():
    assert _redact(
        "fatal: repository 'https://github.com/org/repo.git/' not found"
    ) == ("fatal: repository 'https://github.com/org/repo.git/' not found")


class FakeShell:
    """Records calls; scripted per-command outcomes via a list of
    (cmd_prefix, result)."""

    def __init__(self, scripted: list[tuple[list[str], str | Exception]]) -> None:
        self.scripted = list(scripted)
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str]) -> str:
        self.calls.append(cmd)
        for i, (prefix, result) in enumerate(self.scripted):
            if cmd[: len(prefix)] == prefix:
                del self.scripted[i]
                if isinstance(result, Exception):
                    raise result
                return result
        raise AssertionError(f"unscripted command: {cmd}")


def test_has_staged_changes_true_when_diff_nonempty():
    shell = FakeShell([(["git", "diff", "--cached", "--name-only"], "foo.py\n")])
    assert has_staged_changes(shell) is True


def test_has_staged_changes_false_when_diff_empty():
    shell = FakeShell([(["git", "diff", "--cached", "--name-only"], "")])
    assert has_staged_changes(shell) is False


def test_noop_when_nothing_staged():
    shell = FakeShell([(["git", "diff", "--cached", "--name-only", "-z"], "")])
    result = commit_with_retry("msg-file.txt", shell)
    assert result == {"status": "noop", "reason": "nothing staged to commit"}


def test_commit_succeeds_first_try():
    shell = FakeShell(
        [
            (["git", "diff", "--cached", "--name-only", "-z"], "foo.py\0"),
            (["git", "commit", "-F"], ""),
            (["git", "rev-parse", "HEAD"], "abc123\n"),
        ]
    )
    result = commit_with_retry("msg-file.txt", shell)
    assert result == {"status": "committed", "sha": "abc123", "retried": False}


def test_hook_rejection_retries_once_and_succeeds():
    shell = FakeShell(
        [
            (["git", "diff", "--cached", "--name-only", "-z"], "foo.py\0"),
            (["git", "commit", "-F"], RuntimeError("pre-commit hook failed")),
            (["git", "add", "--", "foo.py"], ""),
            (["git", "commit", "-F"], ""),
            (["git", "rev-parse", "HEAD"], "def456\n"),
        ]
    )
    result = commit_with_retry("msg-file.txt", shell)
    assert result == {"status": "committed", "sha": "def456", "retried": True}


def test_still_failing_after_retry_reports_fail_soft():
    shell = FakeShell(
        [
            (["git", "diff", "--cached", "--name-only", "-z"], "foo.py\0"),
            (["git", "commit", "-F"], RuntimeError("hook failed: lint error")),
            (["git", "add", "--", "foo.py"], ""),
            (["git", "commit", "-F"], RuntimeError("hook failed again: lint error")),
        ]
    )
    result = commit_with_retry("msg-file.txt", shell)
    assert result == {
        "status": "failed",
        "stage": "commit",
        "retried": True,
        "error": "hook failed again: lint error",
    }


def test_staged_check_failure_reports_fail_soft():
    shell = FakeShell(
        [
            (
                ["git", "diff", "--cached", "--name-only", "-z"],
                RuntimeError("git diff failed"),
            )
        ]
    )
    result = commit_with_retry("msg-file.txt", shell)
    assert result == {
        "status": "failed",
        "stage": "staged_check",
        "retried": False,
        "error": "git diff failed",
    }


def test_restage_failure_reports_fail_soft():
    shell = FakeShell(
        [
            (["git", "diff", "--cached", "--name-only", "-z"], "foo.py\0"),
            (["git", "commit", "-F"], RuntimeError("hook failed")),
            (["git", "add", "--", "foo.py"], RuntimeError("permission denied")),
        ]
    )
    result = commit_with_retry("msg-file.txt", shell)
    assert result == {
        "status": "failed",
        "stage": "restage",
        "retried": False,
        "error": "permission denied",
    }


def test_sha_fetch_failure_still_reports_committed():
    shell = FakeShell(
        [
            (["git", "diff", "--cached", "--name-only", "-z"], "foo.py\0"),
            (["git", "commit", "-F"], ""),
            (["git", "rev-parse", "HEAD"], RuntimeError("detached HEAD")),
        ]
    )
    result = commit_with_retry("msg-file.txt", shell)
    assert result == {"status": "committed", "sha": None, "retried": False}


def test_push_success():
    shell = FakeShell([(["git", "push"], "")])
    assert push(shell) == {"status": "pushed"}


def test_push_failure_reports_fail_soft():
    shell = FakeShell([(["git", "push"], RuntimeError("rejected: non-fast-forward"))])
    assert push(shell) == {
        "status": "failed",
        "stage": "push",
        "error": "rejected: non-fast-forward",
    }


def test_auto_commit_noop_skips_push():
    shell = FakeShell([(["git", "diff", "--cached", "--name-only", "-z"], "")])
    result = auto_commit("msg-file.txt", shell)
    assert result == {"status": "noop", "reason": "nothing staged to commit"}
    assert shell.calls == [["git", "diff", "--cached", "--name-only", "-z"]]


def test_auto_commit_failed_commit_skips_push():
    shell = FakeShell(
        [
            (["git", "diff", "--cached", "--name-only", "-z"], "foo.py\0"),
            (["git", "commit", "-F"], RuntimeError("hook failed")),
            (["git", "add", "--", "foo.py"], ""),
            (["git", "commit", "-F"], RuntimeError("hook failed again")),
        ]
    )
    result = auto_commit("msg-file.txt", shell)
    assert result["status"] == "failed"
    assert result["stage"] == "commit"
    assert ["git", "push"] not in shell.calls


def test_auto_commit_committed_and_pushed():
    shell = FakeShell(
        [
            (["git", "diff", "--cached", "--name-only", "-z"], "foo.py\0"),
            (["git", "commit", "-F"], ""),
            (["git", "rev-parse", "HEAD"], "abc123\n"),
            (["git", "push"], ""),
        ]
    )
    result = auto_commit("msg-file.txt", shell)
    assert result == {
        "status": "committed",
        "sha": "abc123",
        "retried": False,
        "pushed": True,
    }


def test_auto_commit_committed_but_push_fails():
    shell = FakeShell(
        [
            (["git", "diff", "--cached", "--name-only", "-z"], "foo.py\0"),
            (["git", "commit", "-F"], ""),
            (["git", "rev-parse", "HEAD"], "abc123\n"),
            (["git", "push"], RuntimeError("rejected: non-fast-forward")),
        ]
    )
    result = auto_commit("msg-file.txt", shell)
    assert result == {
        "status": "failed",
        "stage": "push",
        "sha": "abc123",
        "retried": False,
        "error": "rejected: non-fast-forward",
    }


def test_auto_commit_no_push_flag_skips_push():
    shell = FakeShell(
        [
            (["git", "diff", "--cached", "--name-only", "-z"], "foo.py\0"),
            (["git", "commit", "-F"], ""),
            (["git", "rev-parse", "HEAD"], "abc123\n"),
        ]
    )
    result = auto_commit("msg-file.txt", shell, push_after=False)
    assert result == {
        "status": "committed",
        "sha": "abc123",
        "retried": False,
        "pushed": False,
    }


def test_main_exits_0_and_prints_committed_status_on_success(
    tmp_path: pathlib.Path,
) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-q", "--allow-empty", "-m", "init"], cwd=tmp_path, check=True
    )
    (tmp_path / "foo.txt").write_text("hello\n")
    subprocess.run(["git", "add", "foo.txt"], cwd=tmp_path, check=True)
    (tmp_path / "msg.txt").write_text("test: smoke\n")
    script = pathlib.Path(__file__).parent.parent / "auto_commit.py"

    result = subprocess.run(
        [sys.executable, str(script), "-F", "msg.txt", "--no-push"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert json.loads(result.stdout)["status"] == "committed"


def test_main_exits_1_and_prints_failed_status_on_rejected_commit(
    tmp_path: pathlib.Path,
) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-q", "--allow-empty", "-m", "init"], cwd=tmp_path, check=True
    )
    hooks_dir = tmp_path / ".git" / "hooks"
    hook = hooks_dir / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    (tmp_path / "foo.txt").write_text("hello\n")
    subprocess.run(["git", "add", "foo.txt"], cwd=tmp_path, check=True)
    (tmp_path / "msg.txt").write_text("test: smoke\n")
    script = pathlib.Path(__file__).parent.parent / "auto_commit.py"

    result = subprocess.run(
        [sys.executable, str(script), "-F", "msg.txt", "--no-push"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1
    outcome = json.loads(result.stdout)
    assert outcome["status"] == "failed"
    assert outcome["stage"] == "commit"


def test_main_retry_commits_hook_fix_for_non_ascii_filename(
    tmp_path: pathlib.Path,
) -> None:
    """Regression: quote-escaped paths from `--name-only` (core.quotepath)
    used to break the re-stage of non-ASCII filenames after a hook rejection."""
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-q", "--allow-empty", "-m", "init"], cwd=tmp_path, check=True
    )
    hook = tmp_path / ".git" / "hooks" / "pre-commit"
    # First run: rewrite the staged file in place and reject; second run: pass.
    hook.write_text(
        "#!/bin/sh\n"
        "if [ ! -f .hook-ran ]; then\n"
        "  touch .hook-ran\n"
        "  printf 'fixed\\n' > 'café.txt'\n"
        "  exit 1\n"
        "fi\n"
        "exit 0\n"
    )
    hook.chmod(0o755)
    (tmp_path / "café.txt").write_text("hello\n")
    subprocess.run(["git", "add", "café.txt"], cwd=tmp_path, check=True)
    (tmp_path / "msg.txt").write_text("test: retry\n")
    script = pathlib.Path(__file__).parent.parent / "auto_commit.py"

    result = subprocess.run(
        [sys.executable, str(script), "-F", "msg.txt", "--no-push"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    outcome = json.loads(result.stdout)
    assert outcome["status"] == "committed"
    assert outcome["retried"] is True
    committed = subprocess.run(
        ["git", "show", "HEAD:café.txt"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert committed.stdout == "fixed\n"


def test_main_catchall_reports_internal_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Regression: an exception not converted by the fail-soft layers (e.g.
    UnicodeDecodeError from non-UTF-8 git output) used to escape __main__ as a
    raw traceback instead of a JSON report."""
    import auto_commit as mod

    def boom(*args: object, **kwargs: object) -> None:
        raise ValueError("boom")

    monkeypatch.setattr(mod, "auto_commit", boom)
    rc = mod.main(["-F", "msg.txt", "--no-push"])
    assert rc == 1
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "stage": "internal",
        "error": "ValueError: boom",
    }


def test_auto_commit_fails_soft_when_repo_root_missing(tmp_path: pathlib.Path) -> None:
    """Regression: an OSError from subprocess (bad cwd, git not on PATH) used
    to escape as a raw traceback instead of a JSON fail-soft report."""
    result = auto_commit("msg.txt", repo_root=str(tmp_path / "missing"))
    assert result["status"] == "failed"
    assert result["stage"] == "staged_check"
    assert "could not be run" in result["error"]
