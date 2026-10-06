import subprocess
from pathlib import Path

import check_ruff_format as crf
import pytest
from check_ruff_format import (
    check_ruff_format,
    detect_ruff_format_gate,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _payload(files):
    return {"base_ref": "origin/main", "round": 1, "files": files}


def _py_file(path, start_line=1, side="new"):
    return {
        "path": path,
        "side": side,
        "hunks": [
            {"start_line": start_line, "end_line": start_line, "content": ["x = 1"]}
        ],
        "renamed_from": None,
    }


def _mk_py(tmp_path: Path, rel, start_line=1, side="new"):
    """Create ``rel`` as a real .py file under ``tmp_path`` and return its payload
    entry. check_ruff_format pre-filters anchors to paths that exist on disk, so a
    payload entry must be backed by a real file to reach ruff (see the on-disk
    existence pre-filter in check_ruff_format)."""
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x = 1\n")
    return _py_file(rel, start_line=start_line, side=side)


# ---------------------------------------------------------------------------
# detect_ruff_format_gate
# ---------------------------------------------------------------------------


def test_detect_via_ci_workflow_yml(tmp_path: Path):
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "ci.yml").write_text("steps:\n  - run: uv run ruff format --check .\n")
    assert detect_ruff_format_gate(tmp_path) is True


def test_detect_via_ci_workflow_yaml_extension(tmp_path: Path):
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "lint.yaml").write_text("run: ruff format --check src\n")
    assert detect_ruff_format_gate(tmp_path) is True


def test_detect_via_makefile_command(tmp_path: Path):
    (tmp_path / "Makefile").write_text(
        "lint-ruff-format:\n\tuv run ruff format --check $(SOURCE_PATH)\n"
    )
    assert detect_ruff_format_gate(tmp_path) is True


def test_makefile_hyphenated_target_name_alone_does_not_trigger(tmp_path: Path):
    # A target *named* lint-ruff-format with no `ruff format` command must NOT trigger.
    (tmp_path / "Makefile").write_text("lint-ruff-format:\n\techo skip\n")
    assert detect_ruff_format_gate(tmp_path) is False


def test_detect_via_pyproject_format_table(tmp_path: Path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.ruff.format]\nquote-style = "double"\n'
    )
    assert detect_ruff_format_gate(tmp_path) is True


def test_pyproject_with_only_ruff_lint_does_not_trigger(tmp_path: Path):
    # [tool.ruff] / [tool.ruff.lint] present but no [tool.ruff.format] table.
    (tmp_path / "pyproject.toml").write_text(
        '[tool.ruff]\nline-length = 88\n[tool.ruff.lint]\nselect = ["E"]\n'
    )
    assert detect_ruff_format_gate(tmp_path) is False


def test_no_config_does_not_trigger(tmp_path: Path):
    assert detect_ruff_format_gate(tmp_path) is False


def _enable_gate(tmp_path: Path):
    """Make tmp_path trip the pyproject heuristic."""
    (tmp_path / "pyproject.toml").write_text(
        '[tool.ruff.format]\nquote-style = "double"\n'
    )


def test_empty_hunks_anchors_to_line_one(tmp_path: Path, monkeypatch):
    """A file entry with an empty hunks list must use line 1 as the anchor."""
    _enable_gate(tmp_path)
    seen_args = {}

    def _fake_invoke(args, repo_root):
        seen_args["args"] = args

        class R:
            returncode = 1
            stdout = "Would reformat: nohunks.py\n1 file would be reformatted\n"
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    (tmp_path / "nohunks.py").write_text("x = 1\n")  # must exist on disk to reach ruff
    no_hunks_file = {
        "path": "nohunks.py",
        "side": "new",
        "hunks": [],  # empty
        "renamed_from": None,
    }
    gaps = check_ruff_format(_payload([no_hunks_file]), repo_root=str(tmp_path))
    assert len(gaps) == 1
    assert gaps[0]["start_line"] == 1
    assert gaps[0]["end_line"] == 1


def test_skips_when_gate_not_detected(tmp_path: Path, monkeypatch):
    # No config -> detection False -> ruff is never invoked, no gaps.
    called = {"ran": False}

    def _fake_invoke(args, repo_root):
        called["ran"] = True
        return None

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(_payload([_py_file("a.py")]), repo_root=str(tmp_path))
    assert gaps == []
    assert called["ran"] is False


def test_skips_when_no_python_files(tmp_path: Path, monkeypatch):
    _enable_gate(tmp_path)
    called = {"ran": False}

    def _fake_invoke(args, repo_root):
        called["ran"] = True
        return None

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    md = {
        "path": "README.md",
        "side": "new",
        "hunks": [{"start_line": 1, "end_line": 1, "content": ["# hi"]}],
        "renamed_from": None,
    }
    gaps = check_ruff_format(_payload([md]), repo_root=str(tmp_path))
    assert gaps == []
    assert called["ran"] is False


def test_only_new_side_python_files_are_checked(tmp_path: Path, monkeypatch):
    _enable_gate(tmp_path)
    seen_args = {}

    def _fake_invoke(args, repo_root):
        seen_args["args"] = args

        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    files = [
        _mk_py(tmp_path, "keep.py", start_line=10),
        _py_file("deleted.py", side="old"),  # old-side: filtered before existence check
        _py_file("keep.py", start_line=10),  # duplicate path -> dedup
    ]
    check_ruff_format(_payload(files), repo_root=str(tmp_path))
    # Only the one new-side path is passed to ruff (deduped, no old-side).
    assert seen_args["args"][-1:] == ["keep.py"] or "keep.py" in seen_args["args"]
    assert "deleted.py" not in seen_args["args"]


def test_all_formatted_returns_empty(tmp_path: Path, monkeypatch):
    _enable_gate(tmp_path)

    def _fake_invoke(args, repo_root):
        class R:
            returncode = 0
            stdout = "1 file already formatted\n"
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload([_mk_py(tmp_path, "a.py")]), repo_root=str(tmp_path)
    )
    assert gaps == []


def test_unformatted_file_produces_gap(tmp_path: Path, monkeypatch):
    _enable_gate(tmp_path)

    def _fake_invoke(args, repo_root):
        class R:
            returncode = 1
            stdout = "Would reformat: bad.py\n1 file would be reformatted\n"
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload([_mk_py(tmp_path, "bad.py", start_line=42)]), repo_root=str(tmp_path)
    )
    assert len(gaps) == 1
    g = gaps[0]
    assert g["file"] == "bad.py"
    assert g["side"] == "new"
    assert g["start_line"] == 42  # anchored to the file's first changed hunk line
    assert g["end_line"] == 42
    assert g["severity"] == "medium"
    assert g["title"] == "File not formatted per `ruff format --check`: bad.py"
    assert "ruff format" in g["explanation"]
    assert "ruff format bad.py" in g["suggestion"]


def test_exit_two_is_suppressed(tmp_path: Path, monkeypatch):
    """Exit code 2 (ruff internal/config error) must return [] — no findings."""
    _enable_gate(tmp_path)

    def _fake_invoke(args, repo_root):
        class R:
            returncode = 2
            stdout = "error: unknown option '--bad-flag'\n"
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload([_mk_py(tmp_path, "a.py")]), repo_root=str(tmp_path)
    )
    assert gaps == []  # exit 2 → no parseable lines → None → no gap emitted


def test_phantom_path_is_filtered_before_ruff(tmp_path: Path, monkeypatch):
    """A phantom/stale path (in the diff but absent on disk) is dropped by the
    on-disk existence pre-filter before ruff runs. With no surviving anchors,
    ruff is never invoked and no gaps are emitted."""
    _enable_gate(tmp_path)
    called = {"ran": False}

    def _fake_invoke(args, repo_root):
        called["ran"] = True

        class R:
            returncode = 1
            stdout = ""
            stderr = "error: `phantom.py` does not exist\n"

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload([_py_file("phantom.py")]), repo_root=str(tmp_path)
    )
    assert gaps == []
    assert called["ran"] is False  # phantom dropped pre-filter; ruff not invoked


def test_phantom_path_does_not_suppress_real_findings(tmp_path: Path, monkeypatch):
    """The on-disk existence pre-filter isolates a phantom path to itself: a real,
    unformatted file co-batched with a phantom path still yields its finding.

    This is the regression guard for the batch-suppression gap — previously one
    missing path made ruff exit non-zero with no parseable lines, collapsing the
    whole batch to None and silencing real findings for every other file.
    """
    _enable_gate(tmp_path)
    seen_args = {}

    def _fake_invoke(args, repo_root):
        seen_args["args"] = args

        class R:
            returncode = 1
            stdout = "Would reformat: real.py\n1 file would be reformatted\n"
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    files = [
        _py_file("phantom.py"),  # in diff, absent on disk -> dropped pre-filter
        _mk_py(tmp_path, "real.py", start_line=7),  # real, unformatted -> survives
    ]
    gaps = check_ruff_format(_payload(files), repo_root=str(tmp_path))
    # phantom.py never reaches ruff; real.py does and produces a finding.
    assert "phantom.py" not in seen_args["args"]
    assert any("real.py" in a for a in seen_args["args"])
    assert len(gaps) == 1
    assert gaps[0]["file"] == "real.py"
    assert gaps[0]["start_line"] == 7


def test_exit_one_without_parseable_output_is_conservative(tmp_path: Path, monkeypatch):
    _enable_gate(tmp_path)

    def _fake_invoke(args, repo_root):
        class R:
            returncode = 1
            stdout = ""  # nonzero but nothing parseable
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload([_mk_py(tmp_path, "a.py")]), repo_root=str(tmp_path)
    )
    assert gaps == []  # cannot attribute -> emit nothing


def test_ruff_unavailable_returns_empty(tmp_path: Path, monkeypatch):
    _enable_gate(tmp_path)
    monkeypatch.setattr(crf, "_invoke_ruff", lambda args, repo_root: None)
    gaps = check_ruff_format(
        _payload([_mk_py(tmp_path, "a.py")]), repo_root=str(tmp_path)
    )
    assert gaps == []  # ruff unavailable (OSError) -> skip silently


def test_path_traversal_payload_paths_are_rejected(tmp_path: Path, monkeypatch):
    """diff_payload paths that escape the repo root are silently dropped."""
    _enable_gate(tmp_path)
    seen_args = {}

    def _fake_invoke(args, repo_root):
        seen_args["args"] = args

        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    files = [
        _py_file("../evil.py"),  # parent-traversal escapes tmp_path
        _py_file("/etc/evil.py"),  # absolute path outside repo root
        _mk_py(tmp_path, "safe.py"),  # normal path must be retained
    ]
    check_ruff_format(_payload(files), repo_root=str(tmp_path))
    # ruff was invoked because safe.py survived filtering
    assert "args" in seen_args, "ruff should have been invoked for safe.py"
    assert "../evil.py" not in seen_args["args"]
    assert "/etc/evil.py" not in seen_args["args"]
    assert any("safe.py" in a for a in seen_args["args"])


def test_match_flagged_traversal_paths_in_ruff_output_are_rejected(
    tmp_path: Path, monkeypatch
):
    """Traversal paths echoed by ruff in 'Would reformat:' output are dropped."""
    _enable_gate(tmp_path)
    seen_args = {}

    def _fake_invoke(args, repo_root):
        seen_args["args"] = args

        class R:
            returncode = 1
            stdout = "Would reformat: ../evil.py\n1 file would be reformatted\n"
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    # safe.py passes the input-side _within_root filter.
    # ruff's response lists ../evil.py — a traversal path outside the repo root.
    # _match_flagged's _within_root guard must prevent it from producing a gap.
    gaps = check_ruff_format(
        _payload([_mk_py(tmp_path, "safe.py")]), repo_root=str(tmp_path)
    )
    assert "args" in seen_args, "ruff should have been invoked for safe.py"
    assert any("safe.py" in a for a in seen_args["args"])
    assert gaps == []


def test_symlink_escaping_root_is_dropped(tmp_path: Path, monkeypatch):
    """A diff_payload path that looks safe as a string but resolves outside the
    repo root via a symlink must be silently dropped by _within_root.

    This pins the symlink-following behaviour of _within_root: it calls
    path.resolve() (which follows symlinks) before relative_to(), so a path
    that resolves outside root_resolved is rejected even if the string itself
    appears repo-relative.

    If a future refactor replaces resolve() with a string-only check, this test
    will catch the symlink-escape regression.
    """
    _enable_gate(tmp_path)

    # Create a symlink inside tmp_path whose target is outside tmp_path.
    symlink = tmp_path / "link_out.py"
    symlink.symlink_to("/etc/passwd")

    seen_args: dict = {}

    def _fake_invoke(args, repo_root):
        seen_args["args"] = args

        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)

    files = [
        _py_file("link_out.py"),  # resolves outside tmp_path via symlink
        _mk_py(tmp_path, "safe.py"),  # normal path — must survive
    ]
    check_ruff_format(_payload(files), repo_root=str(tmp_path))

    # ruff must be invoked (safe.py survived), but link_out.py must not reach ruff.
    assert "args" in seen_args, "ruff should have been invoked for safe.py"
    assert "link_out.py" not in seen_args["args"], (
        "_within_root must drop paths that escape the repo root via symlink resolution"
    )
    assert any("safe.py" in a for a in seen_args["args"])


# ---------------------------------------------------------------------------
# _run_ruff_format_fix
# ---------------------------------------------------------------------------


def test_run_ruff_format_fix_returns_true_on_success(tmp_path: Path, monkeypatch):
    def _fake_invoke(args, repo_root):
        assert "--check" not in args

        class R:
            returncode = 0

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    assert crf._run_ruff_format_fix(["a.py"], tmp_path) is True


def test_run_ruff_format_fix_returns_false_when_unavailable(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setattr(crf, "_invoke_ruff", lambda args, repo_root: None)
    assert crf._run_ruff_format_fix(["a.py"], tmp_path) is False


def test_run_ruff_format_fix_returns_false_on_nonzero_exit(tmp_path: Path, monkeypatch):
    def _fake_invoke(args, repo_root):
        class R:
            returncode = 1

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    assert crf._run_ruff_format_fix(["a.py"], tmp_path) is False


# ---------------------------------------------------------------------------
# check_ruff_format(..., autofix=True)
# ---------------------------------------------------------------------------


def test_autofix_false_never_invokes_fix_command(tmp_path: Path, monkeypatch):
    _enable_gate(tmp_path)
    calls = []

    def _fake_invoke(args, repo_root):
        calls.append(args)

        class R:
            returncode = 1
            stdout = "Would reformat: bad.py\n1 file would be reformatted\n"
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload([_mk_py(tmp_path, "bad.py")]), repo_root=str(tmp_path), autofix=False
    )
    assert len(gaps) == 1
    assert len(calls) == 1  # only the --check call; no fix invocation


def test_autofix_fixes_file_and_returns_no_gap(tmp_path: Path, monkeypatch):
    _enable_gate(tmp_path)
    check_calls = {"n": 0}

    def _fake_invoke(args, repo_root):
        if "--check" in args:
            check_calls["n"] += 1
            if check_calls["n"] == 1:

                class R:
                    returncode = 1
                    stdout = "Would reformat: bad.py\n1 file would be reformatted\n"
                    stderr = ""

                return R()

            class R:  # re-check after fix: clean
                returncode = 0
                stdout = ""
                stderr = ""

            return R()

        class R:  # fix invocation (no --check)
            returncode = 0
            stdout = "1 file reformatted\n"
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload([_mk_py(tmp_path, "bad.py", start_line=42)]),
        repo_root=str(tmp_path),
        autofix=True,
    )
    assert gaps == []
    assert check_calls["n"] == 2


def test_autofix_reports_gap_when_fix_command_unavailable(tmp_path: Path, monkeypatch):
    _enable_gate(tmp_path)

    def _fake_invoke(args, repo_root):
        if "--check" in args:

            class R:
                returncode = 1
                stdout = "Would reformat: bad.py\n1 file would be reformatted\n"
                stderr = ""

            return R()
        return None  # fix invocation unavailable/errors

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload([_mk_py(tmp_path, "bad.py", start_line=42)]),
        repo_root=str(tmp_path),
        autofix=True,
    )
    assert len(gaps) == 1
    assert gaps[0]["file"] == "bad.py"


def test_autofix_reports_gap_when_still_flagged_after_fix(tmp_path: Path, monkeypatch):
    _enable_gate(tmp_path)
    check_calls = {"n": 0}

    def _fake_invoke(args, repo_root):
        if "--check" in args:
            check_calls["n"] += 1

            class R:
                returncode = 1
                stdout = "Would reformat: bad.py\n1 file would be reformatted\n"
                stderr = ""

            return R()

        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload([_mk_py(tmp_path, "bad.py", start_line=42)]),
        repo_root=str(tmp_path),
        autofix=True,
    )
    assert len(gaps) == 1
    assert check_calls["n"] == 2


def test_autofix_mixed_batch_drops_fixed_files_despite_fix_nonzero_exit(
    tmp_path: Path, monkeypatch
):
    """Regression: `ruff format` on a batch of files can partially succeed
    (some files rewritten on disk) while the invocation as a whole still
    exits non-zero (e.g. one file in the batch has a syntax error ruff can't
    format). The post-fix re-check must always run and its result must win —
    gating the re-check on `_run_ruff_format_fix`'s own boolean return would
    incorrectly re-report every originally-flagged file, including ones ruff
    already fixed."""
    _enable_gate(tmp_path)
    check_calls = {"n": 0}

    def _fake_invoke(args, repo_root):
        if "--check" in args:
            check_calls["n"] += 1
            if check_calls["n"] == 1:

                class R:
                    returncode = 1
                    stdout = (
                        "Would reformat: bad.py\n"
                        "Would reformat: worse.py\n"
                        "2 files would be reformatted\n"
                    )
                    stderr = ""

                return R()

            class R:  # re-check after fix: bad.py is now clean, worse.py is not
                returncode = 1
                stdout = "Would reformat: worse.py\n1 file would be reformatted\n"
                stderr = ""

            return R()

        class R:  # fix invocation: exits non-zero (mixed-batch outcome)
            returncode = 1
            stdout = ""
            stderr = "error: failed to parse worse.py\n"

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload(
            [
                _mk_py(tmp_path, "bad.py", start_line=1),
                _mk_py(tmp_path, "worse.py", start_line=1),
            ]
        ),
        repo_root=str(tmp_path),
        autofix=True,
    )
    assert [g["file"] for g in gaps] == ["worse.py"]


def test_autofix_inconclusive_recheck_falls_back_to_reporting(
    tmp_path: Path, monkeypatch
):
    """Regression: if the post-fix re-check is inconclusive (None — e.g. a
    nonzero exit with no parseable 'Would reformat' lines), it must NOT be
    coerced to 'clean'. The originally-flagged file must still be reported,
    matching the autofix docstring's promise that a file ruff cannot fix
    falls back to the default report-only behavior."""
    _enable_gate(tmp_path)
    check_calls = {"n": 0}

    def _fake_invoke(args, repo_root):
        if "--check" in args:
            check_calls["n"] += 1
            if check_calls["n"] == 1:

                class R:
                    returncode = 1
                    stdout = "Would reformat: bad.py\n1 file would be reformatted\n"
                    stderr = ""

                return R()

            class R:  # re-check after fix: inconclusive (nonzero, unparseable)
                returncode = 2
                stdout = ""
                stderr = "ruff: internal error\n"

            return R()

        class R:  # fix invocation succeeds
            returncode = 0
            stdout = "1 file reformatted\n"
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload([_mk_py(tmp_path, "bad.py", start_line=42)]),
        repo_root=str(tmp_path),
        autofix=True,
    )
    assert len(gaps) == 1
    assert gaps[0]["file"] == "bad.py"


def test_autofix_logs_fixed_files(tmp_path: Path, monkeypatch, caplog):
    """Files successfully dropped by autofix must be logged at INFO level —
    the only record that the working tree was mutated, since a dropped file
    never reaches `ruff_format_failures` and this step does not stage or
    commit the change."""
    _enable_gate(tmp_path)
    check_calls = {"n": 0}

    def _fake_invoke(args, repo_root):
        if "--check" in args:
            check_calls["n"] += 1
            if check_calls["n"] == 1:

                class R:
                    returncode = 1
                    stdout = "Would reformat: bad.py\n1 file would be reformatted\n"
                    stderr = ""

                return R()

            class R:
                returncode = 0
                stdout = ""
                stderr = ""

            return R()

        class R:
            returncode = 0
            stdout = "1 file reformatted\n"
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    with caplog.at_level("INFO", logger="check_ruff_format"):
        gaps = check_ruff_format(
            _payload([_mk_py(tmp_path, "bad.py", start_line=42)]),
            repo_root=str(tmp_path),
            autofix=True,
        )
    assert gaps == []
    assert any("bad.py" in r.message for r in caplog.records)


# NOTE: No @pytest.mark.integration real-binary test is included. This is consistent
# with the precedent set by all other enrichment scripts (check_python_dependencies.py,
# check_lifecycle_protection_removal.py), which mock subprocess entirely. The real-ruff
# path is exercised during Step 2.5 (make lint-ruff-check lint-ruff-format) and
# Step 8.3 (make lint) as part of the dogfooding gate. If a real-binary test is
# desired in future, confirm CI always has ruff available before adding it.


# ---------------------------------------------------------------------------
# _ruff_argv resolution (issue #349)
# ---------------------------------------------------------------------------


def _which_only(found: dict[str, str]):
    return lambda name: found.get(name)


def test_ruff_argv_prefers_path(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(crf.shutil, "which", _which_only({"ruff": "/usr/bin/ruff"}))
    assert crf._ruff_argv(tmp_path) == ["/usr/bin/ruff"]


_UV_ARGV = ["uv", "run", "--frozen", "--no-sync", "ruff"]


@pytest.mark.parametrize("rel", [".venv/bin/ruff", ".venv/Scripts/ruff.exe"])
def test_ruff_argv_falls_back_to_venv(tmp_path: Path, monkeypatch, rel: str):
    monkeypatch.setattr(crf.shutil, "which", _which_only({"uv": "/usr/bin/uv"}))
    venv_ruff = tmp_path / rel
    venv_ruff.parent.mkdir(parents=True)
    venv_ruff.write_text("")
    assert crf._ruff_argv(tmp_path) == [str(venv_ruff)]  # venv beats uv


def test_ruff_argv_falls_back_to_uv_run(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(crf.shutil, "which", _which_only({"uv": "/usr/bin/uv"}))
    assert crf._ruff_argv(tmp_path) == _UV_ARGV  # non-mutating: no sync, no lock


def test_uv_rung_failed_spawn_yields_no_gaps(tmp_path: Path, monkeypatch, caplog):
    """uv resolves but the project has no ruff: `uv run` exits 2 'Failed to spawn'.
    The existing parser maps nonzero-without-'Would reformat:' to None -> []."""
    _enable_gate(tmp_path)
    monkeypatch.setattr(crf.shutil, "which", _which_only({"uv": "/usr/bin/uv"}))
    seen = []

    def _fake_invoke(args, repo_root):
        seen.append(args)

        class R:
            returncode = 2
            stdout = ""
            stderr = "error: Failed to spawn: `ruff`\n"

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload([_mk_py(tmp_path, "a.py")]), repo_root=str(tmp_path)
    )
    assert seen[0][:5] == _UV_ARGV
    assert gaps == []
    assert "Failed to spawn" in caplog.text  # inconclusive exit leaves a trace


def test_run_ruff_format_fix_uses_resolved_argv(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(crf.shutil, "which", _which_only({}))
    venv_ruff = tmp_path / ".venv" / "bin" / "ruff"
    venv_ruff.parent.mkdir(parents=True)
    venv_ruff.write_text("")
    seen = []

    def _fake_invoke(args, repo_root):
        seen.append(args)
        return None

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    crf._run_ruff_format_fix(["a.py"], tmp_path)
    assert seen[0][0] == str(venv_ruff)


def test_invoke_ruff_logs_when_unrunnable(tmp_path: Path, caplog):
    """Gate configured but ruff unrunnable must leave a log trace (still None)."""
    with caplog.at_level("WARNING", logger=crf.logger.name):
        assert crf._invoke_ruff(["ruff-not-here-349"], tmp_path) is None
    assert "ruff-not-here-349" in caplog.text


def test_ruff_argv_bare_when_nothing_resolves(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(crf.shutil, "which", _which_only({}))
    assert crf._ruff_argv(tmp_path) == ["ruff"]  # OSError -> None downstream


def test_venv_only_ruff_reaches_invocation(tmp_path: Path, monkeypatch):
    """End to end: the issue's scenario — ruff only in .venv — must invoke it."""
    _enable_gate(tmp_path)
    monkeypatch.setattr(crf.shutil, "which", _which_only({}))
    venv_ruff = tmp_path / ".venv" / "bin" / "ruff"
    venv_ruff.parent.mkdir(parents=True)
    venv_ruff.write_text("")
    seen = []

    def _fake_invoke(args, repo_root):
        seen.append(args)

        class R:
            returncode = 1
            stdout = "Would reformat: a.py\n"
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload([_mk_py(tmp_path, "a.py")]), repo_root=str(tmp_path)
    )
    assert seen[0][0] == str(venv_ruff)
    assert len(gaps) == 1


def test_ruff_argv_skips_git_tracked_venv_ruff(tmp_path: Path, monkeypatch):
    """A .venv ruff committed to the branch under review must not be executed."""
    monkeypatch.setattr(crf.shutil, "which", _which_only({}))
    venv_ruff = tmp_path / ".venv" / "bin" / "ruff"
    venv_ruff.parent.mkdir(parents=True)
    venv_ruff.write_text("")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-f", ".venv/bin/ruff"], cwd=tmp_path, check=True)
    assert crf._ruff_argv(tmp_path) == ["ruff"]  # tracked -> skipped, nothing else


def test_ruff_argv_skips_uv_rung_when_venv_ruff_is_tracked(tmp_path: Path, monkeypatch):
    """`uv run` prepends .venv/bin to PATH, so it would execute a tracked venv ruff."""
    monkeypatch.setattr(crf.shutil, "which", _which_only({"uv": "/usr/bin/uv"}))
    venv_ruff = tmp_path / ".venv" / "bin" / "ruff"
    venv_ruff.parent.mkdir(parents=True)
    venv_ruff.write_text("")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-f", ".venv/bin/ruff"], cwd=tmp_path, check=True)
    assert crf._ruff_argv(tmp_path) == ["ruff"]


def test_ruff_argv_skips_venv_ruff_behind_tracked_symlink(tmp_path: Path, monkeypatch):
    """A tracked `.venv -> tools` symlink hides tools/bin/ruff from path-based
    `git ls-files`; the whole venv must still be treated as branch-controlled."""
    monkeypatch.setattr(crf.shutil, "which", _which_only({"uv": "/usr/bin/uv"}))
    (tmp_path / "tools" / "bin").mkdir(parents=True)
    (tmp_path / "tools" / "bin" / "ruff").write_text("")
    (tmp_path / ".venv").symlink_to("tools")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-f", ".venv", "tools"], cwd=tmp_path, check=True)
    assert (tmp_path / ".venv" / "bin" / "ruff").is_file()
    assert crf._ruff_argv(tmp_path) == ["ruff"]
