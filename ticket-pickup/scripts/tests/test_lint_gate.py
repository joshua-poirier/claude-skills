import json
import os
import pathlib
import subprocess
from collections import Counter

import lint_gate
import pytest
from lint_gate import failed_targets, main, new_errors, parse


def test_new_pyright_error_in_changed_file_fails_even_when_base_fails_elsewhere():
    base_out = "/r/other.py:3:1 - error: bad (reportX)\n"
    head_out = (
        base_out + '  /r/pkg/fit.py:10:5 - error: "x" is possibly unbound '
        "(reportPossiblyUnbound)\n"
    )
    assert new_errors(parse(base_out, "/r"), parse(head_out, "/r"), {"pkg/fit.py"}) == [
        'pkg/fit.py: "x" is possibly unbound (reportPossiblyUnbound)'
    ]


def test_preexisting_error_in_changed_file_not_new_when_line_shifts():
    base = parse("/r/a.py:3:1 - error: m\n", "/r")
    head = parse("/r/a.py:9:1 - error: m\n", "/r")
    assert new_errors(base, head, {"a.py"}) == []


def test_second_copy_of_message_is_one_new_error():
    base = parse("a.py:1:1: E1 boom\n", "/r")
    head = parse("a.py:1:1: E1 boom\na.py:7:1: E1 boom\n", "/r")
    assert new_errors(base, head, {"a.py"}) == ["a.py: E1 boom"]


def test_error_in_unchanged_file_ignored():
    head = parse("b.py:1:1: E1 boom\n", "/r")
    assert new_errors(Counter(), head, {"a.py"}) == []


def test_roots_differ_between_base_and_head():
    base = parse("/tmp/wt/pkg/a.py:1:1 - error: m\n", "/tmp/wt")
    head = parse("/home/u/ws/pkg/a.py:1:1 - error: m\n", "/home/u/ws")
    assert new_errors(base, head, {"pkg/a.py"}) == []


def test_typos_two_line_form_parsed():
    out = "error: `teh` should be `the`\n  --> ./a/b.md:4:2\n"
    assert parse(out, "/r") == Counter({("a/b.md", "`teh` should be `the`"): 1})


def test_ruff_concise_form_parsed():
    assert parse("pkg/a.py:1:1: F401 unused import\n", "/r") == Counter(
        {("pkg/a.py", "F401 unused import"): 1}
    )


RUFF_FULL = (
    "F401 [*] `os` imported but unused\n"
    " --> a.py:1:8\n"
    "  |\n"
    "1 | import os\n"
    "  |        ^^\n"
    "  |\n"
    "help: Remove unused import: `os`\n"
    "\n"
    "Found 1 error.\n"
    "[*] 1 fixable with the `--fix` option.\n"
)


def test_ruff_full_form_parsed():
    assert parse(RUFF_FULL, "/r") == Counter(
        {("a.py", "F401 [*] `os` imported but unused"): 1}
    )


def test_dot_slash_and_realpath_root_normalised(tmp_path: pathlib.Path):
    expected = Counter({("a.py", "m"): 1})
    abs_out = f"{os.path.realpath(tmp_path)}/a.py:1:1 - error: m\n"
    assert parse(abs_out, str(tmp_path)) == expected
    assert parse("./a.py:1:1 - error: m\n", str(tmp_path)) == expected


def test_make_noise_lines_not_parsed():
    out = (
        "make: *** [lint] Error 1\n"
        "Makefile:12: recipe for target 'lint' failed\n"
        "1 error, 0 warnings, 0 informations\n"
        "Found 3 errors.\n"
    )
    assert parse(out, "/r") == Counter()


def test_pyright_warning_parsed_and_keyed():
    assert parse("/r/a.py:2:1 - warning: unused (reportUnused)\n", "/r") == Counter(
        {("a.py", "unused (reportUnused)"): 1}
    )


def test_mypy_no_column_form_parsed():
    assert parse("pkg/a.py:12: error: bad type\n", "/r") == Counter(
        {("pkg/a.py", "error: bad type"): 1}
    )


def test_orphan_typos_error_does_not_pair_with_later_location():
    out = "error: `teh` should be `the`\nsome other line\n  --> ./a/b.md:4:2\n"
    assert parse(out, "/r") == Counter()


def test_pyright_header_and_continuation_lines_ignored():
    out = (
        "/r/a.py\n"
        '  /r/a.py:4:9 - error: Type "int" is not assignable (reportAssignmentType)\n'
        '    Type "int" is not assignable to type "str"\n'
        '      "int" is not assignable to "str"\n'
        "1 error, 0 warnings, 0 informations\n"
    )
    assert parse(out, "/r") == Counter(
        {("a.py", 'Type "int" is not assignable (reportAssignmentType)'): 1}
    )


def _git(repo: pathlib.Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def _worktrees(repo: pathlib.Path) -> int:
    out = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return sum(1 for line in out.splitlines() if line.startswith("worktree "))


def _repo(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    base_files: dict[str, str],
    head_files: dict[str, str] | None = None,
) -> pathlib.Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    _git(repo, "init", "-q")
    for name, text in base_files.items():
        (repo / name).write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "branch", "base")
    if head_files is not None:
        for name, text in head_files.items():
            (repo / name).write_text(text)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "head")
    return repo


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> dict[str, object]:
    assert main(list(argv)) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1
    return json.loads(out[-1])


FAIL_OLD = 'lint:\n\t@echo "a.py:1:1: E1 boom"; exit 1\n'
FAIL_OLD_NEW = 'lint:\n\t@echo "a.py:1:1: E1 boom"; echo "a.py:2:1: E2 new"; exit 1\n'


def test_new_error_in_changed_file_reported(tmp_path, monkeypatch, capsys):
    repo = _repo(
        tmp_path,
        monkeypatch,
        {"a.py": "x = 1\n", "Makefile": FAIL_OLD},
        {"a.py": "x = 2\n", "Makefile": FAIL_OLD_NEW},
    )
    res = _run(capsys, "--base", "base")
    assert res["status"] == "new-errors"
    assert res["new"] == ["a.py: E2 new"]
    assert res["preexisting"] == 1
    assert _worktrees(repo) == 1


def test_new_ruff_full_error_reported_when_base_also_fails(
    tmp_path, monkeypatch, capsys
):
    (tmp_path / "ruff.txt").write_text(RUFF_FULL)
    makefile = (
        'lint:\n\t@echo "y.py:1:1: E0 old"; '
        f"test -f a.py && cat {tmp_path / 'ruff.txt'}; exit 1\n"
    )
    _repo(tmp_path, monkeypatch, {"Makefile": makefile}, {"a.py": "import os\n"})
    res = _run(capsys, "--base", "base")
    assert res["status"] == "new-errors"
    assert res["new"] == ["a.py: F401 [*] `os` imported but unused"]


def test_no_makefile_lint_target_skipped(tmp_path, monkeypatch, capsys):
    _repo(tmp_path, monkeypatch, {"a.py": "x\n"})
    res = _run(capsys, "--base", "base")
    assert res["status"] == "skipped"
    assert res["reason"]


def test_head_lint_passes_is_ok_without_base_run(tmp_path, monkeypatch, capsys):
    repo = _repo(tmp_path, monkeypatch, {"Makefile": "lint:\n\t@true\n"})
    res = _run(capsys, "--base", "base")
    assert res["status"] == "ok"
    assert res["new"] == []
    assert _worktrees(repo) == 1


def test_earlier_failing_target_does_not_hide_later_errors(
    tmp_path, monkeypatch, capsys
):
    makefile = (
        "lint: a b\n"
        'a:\n\t@echo "y.py:1:1: E0 old"; exit 1\n'
        'b:\n\t@test -f x.py && echo "x.py:1:1: E1 new"; exit 1\n'
    )
    _repo(tmp_path, monkeypatch, {"Makefile": makefile}, {"x.py": "x\n"})
    res = _run(capsys, "--base", "base")
    assert res["status"] == "new-errors"
    assert res["new"] == ["x.py: E1 new"]


def test_failed_targets_parsed_from_old_and_new_make():
    out = "make: *** [a] Error 1\nmake[1]: *** [Makefile:5: b] Error 2\n"
    assert failed_targets(out) == {"a", "b"}


def test_target_failing_only_on_head_is_new_despite_old_errors_elsewhere(
    tmp_path, monkeypatch, capsys
):
    makefile = (
        "lint: a b\n"
        'a:\n\t@echo "y.py:1:1: E0 old"; exit 1\n'
        "b:\n\t@test ! -f x.py || (echo unparseable; exit 1)\n"
    )
    _repo(tmp_path, monkeypatch, {"Makefile": makefile}, {"x.py": "x\n"})
    res = _run(capsys, "--base", "base")
    assert res["status"] == "new-errors"
    assert res["new"] == ["make b: fails on head only"]


def test_target_failing_only_from_untracked_file_is_not_new(
    tmp_path, monkeypatch, capsys
):
    makefile = (
        "lint: a b\n"
        'a:\n\t@echo "y.py:1:1: E0 old"; exit 1\n'
        'b:\n\t@test ! -f u.py || (echo "u.py:1:1: E9 junk"; exit 1)\n'
    )
    repo = _repo(tmp_path, monkeypatch, {"Makefile": makefile})
    (repo / "u.py").write_text("x\n")
    res = _run(capsys, "--base", "base")
    assert res["status"] == "ok"
    assert res["new"] == []


def test_target_failing_only_on_head_from_tracked_unchanged_file_is_new(
    tmp_path, monkeypatch, capsys
):
    makefile = (
        'lint: a\na:\n\t@test ! -f x.py || (echo "y.py:1:1: E1 caller broke"; exit 1)\n'
    )
    _repo(tmp_path, monkeypatch, {"Makefile": makefile, "y.py": "y\n"}, {"x.py": "x\n"})
    res = _run(capsys, "--base", "base")
    assert res["status"] == "new-errors"
    assert res["new"] == ["make a: fails on head only"]


def test_failing_run_with_no_parsed_diagnostics_is_unavailable(
    tmp_path, monkeypatch, capsys
):
    _repo(tmp_path, monkeypatch, {"Makefile": "lint:\n\t@echo nope; exit 1\n"})
    res = _run(capsys, "--base", "base")
    assert res["status"] == "unavailable"
    assert res["reason"]


def test_clean_base_reports_head_errors_as_new(tmp_path, monkeypatch, capsys):
    _repo(
        tmp_path,
        monkeypatch,
        {"a.py": "x = 1\n", "Makefile": "lint:\n\t@true\n"},
        {"a.py": "x = 2\n", "Makefile": FAIL_OLD},
    )
    res = _run(capsys, "--base", "base")
    assert res["status"] == "new-errors"
    assert res["new"] == ["a.py: E1 boom"]


def test_base_run_with_no_parsed_diagnostics_is_unavailable(
    tmp_path, monkeypatch, capsys
):
    _repo(
        tmp_path,
        monkeypatch,
        {"Makefile": "lint:\n\t@echo nope; exit 1\n"},
        {"Makefile": FAIL_OLD},
    )
    res = _run(capsys, "--base", "base")
    assert res["status"] == "unavailable"


def test_base_timeout_is_unavailable_and_worktree_removed(
    tmp_path, monkeypatch, capsys
):
    repo = _repo(tmp_path, monkeypatch, {"Makefile": FAIL_OLD}, {"a.py": "x\n"})
    real = lint_gate._run_lint
    calls: list[str] = []

    def fake(cwd: str, env: dict[str, str]) -> tuple[int, str]:
        calls.append(cwd)
        if len(calls) == 2:
            raise subprocess.TimeoutExpired("make", 1)
        return real(cwd, env)

    monkeypatch.setattr(lint_gate, "_run_lint", fake)
    res = _run(capsys, "--base", "base")
    assert res["status"] == "unavailable"
    assert res["reason"]
    assert _worktrees(repo) == 1


def test_unresolvable_base_is_unavailable(tmp_path, monkeypatch, capsys):
    _repo(tmp_path, monkeypatch, {"Makefile": FAIL_OLD})
    for ref in ("no-such-ref", "--output=x"):
        assert _run(capsys, f"--base={ref}")["status"] == "unavailable"


def test_non_utf8_lint_output_still_one_json_line(tmp_path, monkeypatch, capsys):
    _repo(
        tmp_path,
        monkeypatch,
        {"Makefile": "lint:\n\t@printf 'a.py:1:1: E1 \\377bad\\n'; exit 1\n"},
    )
    _run(capsys, "--base", "base")


def test_unavailable_writes_reason_and_output_tail_to_stderr(
    tmp_path, monkeypatch, capsys
):
    _repo(tmp_path, monkeypatch, {"Makefile": "lint:\n\t@echo nope; exit 1\n"})
    assert main(["--base", "base"]) == 0
    err = capsys.readouterr().err
    assert "head lint failed with no parseable diagnostics" in err
    assert "nope" in err
