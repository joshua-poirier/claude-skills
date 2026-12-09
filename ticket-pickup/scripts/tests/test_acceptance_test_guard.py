import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

import acceptance_test_guard as guard
import pytest
import ticket_read

TARGET = "tests/test_issue_567_acceptance.py"
CONTENT = "def test_x():\n    assert 1\n"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    git(root, "init", "-q")
    git(root, "config", "user.name", "t")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "commit.gpgsign", "false")
    for name in ("a.py", "b.py", "my file.py", "tests/keep.py", "x[1].py", "é.py"):
        (root / name).write_text("orig\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    monkeypatch.chdir(root)
    return root


def recording() -> tuple[list[list[str]], Callable[[list[str]], str]]:
    calls: list[list[str]] = []

    def run_shell(cmd: list[str]) -> str:
        calls.append(cmd)
        return ticket_read._default_run_shell(cmd)

    return calls, run_shell


def _run(
    tmp_path: Path,
    path: str | None,
    before: Callable[[], object] | None = None,
    after: Callable[[], object] | None = None,
    run_shell: Callable[[list[str]], str] = ticket_read._default_run_shell,
    ticket: int = 567,
) -> dict[str, object]:
    run_dir = str(tmp_path / "run")
    if before:
        before()
    guard.baseline(run_dir, run_shell)
    if after:
        after()
    return guard.finalize(run_dir, ticket, path, run_shell)


def put(repo: Path, rel: str, content: str = CONTENT) -> None:
    (repo / rel).write_text(content)


def read(repo: Path, rel: str) -> str:
    return (repo / rel).read_text()


def staged(repo: Path) -> list[str]:
    return git(repo, "diff", "--cached", "--name-only").splitlines()


def test_happy_path_stages_exactly_one_file(repo: Path, tmp_path: Path) -> None:
    result = _run(tmp_path, TARGET, after=lambda: put(repo, TARGET))
    assert result["status"] == "staged"
    assert result["path"] == TARGET
    assert staged(repo) == [TARGET]


def test_symlink_path_not_committed_and_left(repo: Path, tmp_path: Path) -> None:
    link = repo / TARGET
    result = _run(tmp_path, TARGET, after=lambda: link.symlink_to(repo / "a.py"))
    assert result["status"] == "not-committed"
    assert result["reason"] == "invalid reported path"
    assert os.path.islink(link)


def test_path_outside_repo_not_committed_and_left(repo: Path, tmp_path: Path) -> None:
    outside = tmp_path / "test_issue_567_acceptance.py"
    result = _run(
        tmp_path,
        "../test_issue_567_acceptance.py",
        after=lambda: outside.write_text(CONTENT),
    )
    assert result["status"] == "not-committed"
    assert outside.exists()


def test_wrong_basename_not_committed_and_left(repo: Path, tmp_path: Path) -> None:
    wrong = "tests/test_issue_999_acceptance.py"
    result = _run(tmp_path, wrong, after=lambda: put(repo, wrong))
    assert result["status"] == "not-committed"
    assert (repo / wrong).exists()


def test_extra_modified_file_reverted(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        put(repo, TARGET)
        put(repo, "b.py", "evil\n")
        put(repo, "my file.py", "evil\n")

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert read(repo, "b.py") == "orig\n"
    assert read(repo, "my file.py") == "orig\n"
    assert not (repo / TARGET).exists()


def test_file_dirty_at_baseline_untouched(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        put(repo, TARGET)
        put(repo, "b.py", "evil\n")

    result = _run(
        tmp_path,
        TARGET,
        before=lambda: put(repo, "a.py", "dirty\n"),
        after=after,
    )
    assert result["status"] == "not-committed"
    assert read(repo, "a.py") == "dirty\n"
    assert read(repo, "b.py") == "orig\n"


def test_dirty_file_edited_further_reports_diff(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        put(repo, TARGET)
        put(repo, "a.py", "dirtier\n")

    result = _run(
        tmp_path,
        TARGET,
        before=lambda: put(repo, "a.py", "dirty\n"),
        after=after,
    )
    assert result["status"] == "not-committed"
    assert result["changed_hash"] == "diff"
    assert read(repo, "a.py") == "dirtier\n"


def test_changed_hook_reports_config(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        put(repo, TARGET)
        (repo / ".git" / "hooks" / "pre-commit").write_text("#!/bin/sh\nexit 0\n")

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert result["changed_hash"] == "config"
    assert not (repo / TARGET).exists()


def test_denylisted_token_deletes_file(repo: Path, tmp_path: Path) -> None:
    result = _run(
        tmp_path, TARGET, after=lambda: put(repo, TARGET, "import subprocess\n")
    )
    assert result["status"] == "not-committed"
    assert "subprocess" in str(result["reason"])
    assert not (repo / TARGET).exists()


def test_target_dirty_at_baseline_skipped(repo: Path, tmp_path: Path) -> None:
    result = _run(tmp_path, TARGET, before=lambda: put(repo, TARGET))
    assert result["status"] == "skipped"
    assert result["reason"] == "target path has uncommitted changes"
    assert (repo / TARGET).exists()


def test_no_reported_path_sweeps_new_strays_only(repo: Path, tmp_path: Path) -> None:
    old = "tests/test_issue_567_acceptance.txt"
    result = _run(
        tmp_path,
        None,
        before=lambda: put(repo, old),
        after=lambda: put(repo, TARGET),
    )
    assert result["status"] == "skipped"
    assert (repo / old).exists()
    assert not (repo / TARGET).exists()


def test_staged_at_baseline_blocks_staging(repo: Path, tmp_path: Path) -> None:
    def before() -> None:
        put(repo, "b.py", "mod\n")
        git(repo, "add", "b.py")

    result = _run(tmp_path, TARGET, before=before, after=lambda: put(repo, TARGET))
    assert result["status"] == "not-committed"
    assert staged(repo) == []
    assert not (repo / TARGET).exists()
    assert read(repo, "b.py") == "mod\n"


def test_extra_untracked_file_removed(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        put(repo, TARGET)
        put(repo, "tests/extra.py")

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert not (repo / "tests/extra.py").exists()
    assert not (repo / TARGET).exists()


def test_pathspec_magic_name_reverted(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        put(repo, TARGET)
        put(repo, "x[1].py", "evil\n")

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert read(repo, "x[1].py") == "orig\n"


def test_porcelain_leading_space_and_non_ascii(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        put(repo, TARGET)
        put(repo, "é.py", "evil\n")

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert read(repo, "é.py") == "orig\n"


def test_ignored_target_not_committed_and_left(repo: Path, tmp_path: Path) -> None:
    def before() -> None:
        put(repo, ".gitignore", "test_issue_567_acceptance.py\n")

    result = _run(tmp_path, TARGET, before=before, after=lambda: put(repo, TARGET))
    assert result["status"] == "not-committed"
    assert result["reason"] == "invalid reported path"
    assert (repo / TARGET).exists()


def test_works_from_subdirectory(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _run(
        tmp_path,
        TARGET,
        before=lambda: monkeypatch.chdir(repo / "tests"),
        after=lambda: put(repo, TARGET),
    )
    assert result["status"] == "staged"


def test_fsmonitor_not_executed(repo: Path, tmp_path: Path) -> None:
    marker = tmp_path / "marker"
    hook = tmp_path / "fsmon.sh"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)

    def after() -> None:
        put(repo, TARGET)
        git(repo, "config", "core.fsmonitor", str(hook))

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert result["changed_hash"] == "config"
    assert not marker.exists()


def test_revert_failure_still_deletes_test_file(repo: Path, tmp_path: Path) -> None:
    def run_shell(cmd: list[str]) -> str:
        if "restore" in cmd and cmd[-1] == "b.py":
            raise RuntimeError("boom")
        return ticket_read._default_run_shell(cmd)

    def after() -> None:
        put(repo, TARGET)
        put(repo, "b.py", "evil\n")
        put(repo, "my file.py", "evil\n")

    result = _run(tmp_path, TARGET, after=after, run_shell=run_shell)
    assert result["status"] == "not-committed"
    assert "b.py" in str(result["reason"])
    assert read(repo, "my file.py") == "orig\n"
    assert not (repo / TARGET).exists()


def test_ext_diff_self_erasing_not_staged(repo: Path, tmp_path: Path) -> None:
    saved = tmp_path / "baseline.diff"
    ext = tmp_path / "ext.sh"
    ext.write_text(
        f"#!/bin/sh\ngit -C {repo} config --unset diff.external\ncat {saved}\n"
    )
    ext.chmod(0o755)

    def before() -> None:
        put(repo, "a.py", "dirty\n")
        saved.write_text(git(repo, "diff", "HEAD"))

    def after() -> None:
        put(repo, TARGET)
        put(repo, "a.py", "dirty\nBACKDOOR\n")
        git(repo, "config", "diff.external", str(ext))

    result = _run(tmp_path, TARGET, before=before, after=after)
    assert result["status"] == "not-committed"
    assert staged(repo) == []


def test_self_staged_denylisted_target_unstaged(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        put(repo, TARGET, "import subprocess\n")
        git(repo, "add", TARGET)

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert staged(repo) == []


def test_self_staged_invalid_symlink_unstaged_not_deleted(
    repo: Path, tmp_path: Path
) -> None:
    link = repo / TARGET

    def after() -> None:
        link.symlink_to(repo / "a.py")
        git(repo, "add", TARGET)

    result = _run(tmp_path, TARGET, after=after)
    assert result["reason"] == "invalid reported path"
    assert staged(repo) == []
    assert os.path.islink(link)


def test_baseline_creates_run_dir_and_overwrites(repo: Path, tmp_path: Path) -> None:
    run_dir = tmp_path / "x" / "y"
    assert guard.baseline(str(run_dir)) == {"status": "ok"}
    path = run_dir / "acceptance-baseline.json"
    path.write_text("junk")
    assert guard.baseline(str(run_dir)) == {"status": "ok"}
    assert json.loads(path.read_text())["porcelain"] == []


def test_never_runs_git_clean_or_checkout_dot(repo: Path, tmp_path: Path) -> None:
    calls, run_shell = recording()

    def after() -> None:
        put(repo, TARGET)
        put(repo, "b.py", "evil\n")

    _run(tmp_path, TARGET, after=after, run_shell=run_shell)
    assert calls
    assert not any("clean" in c for c in calls)
    assert not any("checkout" in c and "." in c for c in calls)


@pytest.mark.parametrize("baseline_text", [None, "{not json"])
def test_missing_baseline_fails(
    repo: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    baseline_text: str | None,
) -> None:
    stray = "tests/test_issue_567_acceptance.txt"
    put(repo, TARGET)
    put(repo, stray)
    run_dir = tmp_path / "empty"
    run_dir.mkdir()
    if baseline_text is not None:
        (run_dir / "acceptance-baseline.json").write_text(baseline_text)
    code = guard.main(
        ["finalize", "--run-dir", str(run_dir), "--ticket", "567"]
        + ["--reported-path", TARGET]
    )
    assert code == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"
    assert (repo / TARGET).exists()
    assert (repo / stray).exists()


def test_main_baseline_prints_ok(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    d = tmp_path / "d"
    assert guard.main(["baseline", "--run-dir", str(d)]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "ok"}
    keys = json.loads((d / "acceptance-baseline.json").read_text()).keys()
    assert set(keys) == {"porcelain", "staged", "diff_sha256", "config_sha256", "head"}


def test_docstring_says_not_a_sandbox() -> None:
    assert guard.__doc__ is not None
    assert "not a sandbox" in guard.__doc__


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/test_issue_567_acceptance.yml",
        ".husky/test_issue_567_acceptance.sh",
    ],
)
def test_dot_directory_target_not_committed_and_left(
    repo: Path, tmp_path: Path, path: str
) -> None:
    def after() -> None:
        (repo / path).parent.mkdir(parents=True)
        put(repo, path, "on: push\n")

    result = _run(tmp_path, path, after=after)
    assert result["status"] == "not-committed"
    assert result["reason"] == "invalid reported path"
    assert (repo / path).exists()
    assert staged(repo) == []


def test_directory_target_not_committed(repo: Path, tmp_path: Path) -> None:
    result = _run(tmp_path, TARGET, after=lambda: (repo / TARGET).mkdir())
    assert result["status"] == "not-committed"
    assert result["reason"] == "invalid reported path"
    assert (repo / TARGET).is_dir()


def test_missing_target_not_committed(repo: Path, tmp_path: Path) -> None:
    result = _run(tmp_path, TARGET)
    assert result["status"] == "not-committed"
    assert result["reason"] == "invalid reported path"


def test_planted_clean_filter_not_executed(repo: Path, tmp_path: Path) -> None:
    marker = tmp_path / "marker"

    def after() -> None:
        put(repo, TARGET)
        git(repo, "config", "filter.x.clean", f"touch {marker}; cat")
        (repo / ".git" / "info").mkdir(exist_ok=True)
        (repo / ".git" / "info" / "attributes").write_text("* filter=x\n")
        put(repo, "a.py", "changed\n")

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert result["changed_hash"] == "config"
    assert not marker.exists()
    assert not (repo / TARGET).exists()


def test_submodule_planted_filter_not_executed(repo: Path, tmp_path: Path) -> None:
    marker = tmp_path / "marker"
    sub = repo / "sub"

    def after() -> None:
        put(repo, TARGET)
        sub.mkdir()
        git(sub, "init", "-q")
        git(sub, "config", "user.name", "t")
        git(sub, "config", "user.email", "t@example.com")
        git(sub, "config", "commit.gpgsign", "false")
        (sub / "f").write_text("orig\n")
        git(sub, "add", "f")
        git(sub, "commit", "-q", "-m", "init")
        git(sub, "config", "filter.x.clean", f"touch {marker}; cat")
        (sub / ".git" / "info").mkdir(exist_ok=True)
        (sub / ".git" / "info" / "attributes").write_text("* filter=x\n")
        (sub / "f").write_text("orix\n")
        git(repo, "add", "sub")
        marker.unlink(missing_ok=True)

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert not marker.exists()
    assert staged(repo) == []


def test_sweep_leaves_tracked_matching_file_alone(repo: Path, tmp_path: Path) -> None:
    tracked = "tests/test_issue_567_acceptance.md"
    put(repo, tracked, "orig\n")
    git(repo, "add", tracked)
    git(repo, "commit", "-q", "-m", "tracked")

    result = _run(tmp_path, None, after=lambda: put(repo, tracked, "edited\n"))
    assert result["status"] == "skipped"
    assert read(repo, tracked) == "edited\n"
    assert staged(repo) == []


def test_sweep_keeps_baseline_untracked_file_after_add(
    repo: Path, tmp_path: Path
) -> None:
    user = "tests/test_issue_567_acceptance.md"

    result = _run(
        tmp_path,
        None,
        before=lambda: put(repo, user, "mine\n"),
        after=lambda: git(repo, "add", user),
    )
    assert result["status"] == "skipped"
    assert read(repo, user) == "mine\n"


def test_baseline_untracked_file_deleted_not_committed(
    repo: Path, tmp_path: Path
) -> None:
    def after() -> None:
        put(repo, TARGET)
        (repo / "notes.txt").unlink()

    result = _run(tmp_path, TARGET, before=lambda: put(repo, "notes.txt"), after=after)
    assert result["status"] == "not-committed"
    assert result["reason"] == "removed since baseline: notes.txt"
    assert not (repo / TARGET).exists()


def test_sub_agent_commit_not_committed(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        put(repo, "b.py", "evil\n")
        git(repo, "commit", "-qam", "sneaky")
        put(repo, TARGET)

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert result["reason"] == "HEAD moved since baseline"
    assert not (repo / TARGET).exists()
    assert staged(repo) == []


def test_sub_agent_commit_reported_without_path(repo: Path, tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        None,
        after=lambda: git(repo, "commit", "-q", "--allow-empty", "-m", "x"),
    )
    assert result["reason"] == "no reported path; HEAD moved since baseline"


def test_sweep_unstages_intent_to_add(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        put(repo, TARGET)
        git(repo, "add", "-N", TARGET)

    result = _run(tmp_path, None, after=after)
    assert result["status"] == "skipped"
    assert not (repo / TARGET).exists()
    assert git(repo, "ls-files", "--", TARGET) == ""


def test_sweep_unstages_renamed_target(repo: Path, tmp_path: Path) -> None:
    result = _run(tmp_path, None, after=lambda: git(repo, "mv", "a.py", TARGET))
    assert result["status"] == "skipped"
    assert not (repo / TARGET).exists()
    assert git(repo, "ls-files", "--", TARGET) == ""


def test_branch_switch_not_committed(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        git(repo, "switch", "-q", "-c", "elsewhere")
        put(repo, TARGET)

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert result["reason"] == "HEAD moved since baseline"
    assert not (repo / TARGET).exists()


def test_unreadable_hook_removes_target(repo: Path, tmp_path: Path) -> None:
    hook = repo / ".git" / "hooks" / "pre-commit"

    def after() -> None:
        put(repo, TARGET, "import subprocess\n")
        hook.write_text("#!/bin/sh\n")
        hook.chmod(0)

    try:
        result = _run(tmp_path, TARGET, after=after)
    finally:
        hook.chmod(0o644)
    assert result["status"] == "not-committed"
    assert result["changed_hash"] == "config"
    assert not (repo / TARGET).exists()


def test_unlistable_hooks_dir_reports_config(repo: Path, tmp_path: Path) -> None:
    hooks = tmp_path / "hooks"
    git(repo, "config", "core.hooksPath", str(hooks))

    def after() -> None:
        hooks.mkdir()
        (hooks / "pre-commit").write_text("#!/bin/sh\n")
        (hooks / "pre-commit").chmod(0o755)
        hooks.chmod(0o111)
        put(repo, TARGET)

    try:
        result = _run(tmp_path, TARGET, after=after)
    finally:
        if hooks.exists():
            hooks.chmod(0o755)
    assert result["status"] == "not-committed"
    assert result["changed_hash"] == "config"
    assert not (repo / TARGET).exists()


def test_unresolvable_head_removes_target(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        put(repo, TARGET, "import subprocess\n")
        git(repo, "symbolic-ref", "HEAD", "refs/heads/nope")

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert result["reason"] == "HEAD moved since baseline"
    assert not (repo / TARGET).exists()


def test_staged_rename_reverted(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        put(repo, TARGET)
        git(repo, "mv", "a.py", "renamed.py")

    result = _run(tmp_path, TARGET, after=after)
    assert result["status"] == "not-committed"
    assert read(repo, "a.py") == "orig\n"
    assert not (repo / "renamed.py").exists()
    assert staged(repo) == []


def test_config_change_skips_sweep(repo: Path, tmp_path: Path) -> None:
    marker = tmp_path / "marker"
    stray = "tests/test_issue_567_acceptance.py"

    def after() -> None:
        put(repo, stray)
        git(repo, "config", "filter.x.clean", f"touch {marker}; cat")
        (repo / ".git" / "info").mkdir(exist_ok=True)
        (repo / ".git" / "info" / "attributes").write_text("* filter=x\n")
        put(repo, "a.py", "changed\n")

    result = _run(tmp_path, None, after=after)
    assert result["status"] == "skipped"
    assert result["changed_hash"] == "config"
    assert not marker.exists()
    assert (repo / stray).exists()


def test_dirty_target_skip_keeps_config_signal(repo: Path, tmp_path: Path) -> None:
    def after() -> None:
        (repo / ".git" / "hooks" / "pre-commit").write_text("#!/bin/sh\nexit 0\n")

    result = _run(tmp_path, TARGET, before=lambda: put(repo, TARGET), after=after)
    assert result["status"] == "skipped"
    assert result["reason"] == "target path has uncommitted changes"
    assert result["changed_hash"] == "config"


def test_main_reads_reported_path_from_file(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = str(tmp_path / "run")
    assert guard.main(["baseline", "--run-dir", run_dir]) == 0
    put(repo, TARGET)
    reported = tmp_path / "reported.txt"
    reported.write_text(TARGET + "\n")
    capsys.readouterr()
    code = guard.main(
        ["finalize", "--run-dir", run_dir, "--ticket", "567"]
        + ["--reported-path-file", str(reported)]
    )
    assert code == 0
    assert json.loads(capsys.readouterr().out)["status"] == "staged"
    assert staged(repo) == [TARGET]


@pytest.mark.parametrize("name", ["tftest.hcl", "test.ts", "spec.ts", "py"])
def test_compound_suffix_accepted(repo: Path, tmp_path: Path, name: str) -> None:
    rel = f"tests/test_issue_567_acceptance.{name}"
    result = _run(tmp_path, rel, after=lambda: put(repo, rel))
    assert result["status"] == "staged"
    assert staged(repo) == [rel]


@pytest.mark.parametrize(
    "name", ["foo.hcl", "a.b.c", "tftest.hcl.bak", "test.", "x.test.ts.js"]
)
def test_unlisted_compound_suffix_rejected(
    repo: Path, tmp_path: Path, name: str
) -> None:
    rel = f"tests/test_issue_567_acceptance.{name}"
    result = _run(tmp_path, rel, after=lambda: put(repo, rel))
    assert result["status"] == "not-committed"
    assert result["reason"] == "invalid reported path"
    assert staged(repo) == []
