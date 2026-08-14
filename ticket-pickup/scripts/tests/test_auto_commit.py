from auto_commit import commit_with_retry, has_staged_changes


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
    shell = FakeShell([(["git", "diff", "--cached", "--name-only"], "")])
    result = commit_with_retry("msg-file.txt", shell)
    assert result == {"status": "noop", "reason": "nothing staged to commit"}


def test_commit_succeeds_first_try():
    shell = FakeShell(
        [
            (["git", "diff", "--cached", "--name-only"], "foo.py\n"),
            (["git", "commit", "-F"], ""),
            (["git", "rev-parse", "HEAD"], "abc123\n"),
        ]
    )
    result = commit_with_retry("msg-file.txt", shell)
    assert result == {"status": "committed", "sha": "abc123", "retried": False}


def test_hook_rejection_retries_once_and_succeeds():
    shell = FakeShell(
        [
            (["git", "diff", "--cached", "--name-only"], "foo.py\n"),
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
            (["git", "diff", "--cached", "--name-only"], "foo.py\n"),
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
