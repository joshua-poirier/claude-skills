from pathlib import Path

import check_ruff_format as crf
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
        _py_file("keep.py", start_line=10),
        _py_file("deleted.py", side="old"),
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
    gaps = check_ruff_format(_payload([_py_file("a.py")]), repo_root=str(tmp_path))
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
        _payload([_py_file("bad.py", start_line=42)]), repo_root=str(tmp_path)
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
    gaps = check_ruff_format(_payload([_py_file("a.py")]), repo_root=str(tmp_path))
    assert gaps == []  # exit 2 → no parseable lines → None → no gap emitted


def test_file_not_found_on_disk_is_suppressed(tmp_path: Path, monkeypatch):
    """A phantom/stale path: ruff errors → nonzero exit, no parseable lines → None → [].

    Known batch-suppression risk: one missing file silences the whole batch.
    """
    _enable_gate(tmp_path)
    # ruff exits non-zero with no 'Would reformat' lines when a named file is absent.

    def _fake_invoke(args, repo_root):
        class R:
            returncode = 1
            stdout = ""
            stderr = "error: `phantom.py` does not exist\n"

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(
        _payload([_py_file("phantom.py")]), repo_root=str(tmp_path)
    )
    assert gaps == []  # conservative: missing file → None → no gaps


def test_exit_one_without_parseable_output_is_conservative(tmp_path: Path, monkeypatch):
    _enable_gate(tmp_path)

    def _fake_invoke(args, repo_root):
        class R:
            returncode = 1
            stdout = ""  # nonzero but nothing parseable
            stderr = ""

        return R()

    monkeypatch.setattr(crf, "_invoke_ruff", _fake_invoke)
    gaps = check_ruff_format(_payload([_py_file("a.py")]), repo_root=str(tmp_path))
    assert gaps == []  # cannot attribute -> emit nothing


def test_ruff_unavailable_returns_empty(tmp_path: Path, monkeypatch):
    _enable_gate(tmp_path)
    monkeypatch.setattr(crf, "_invoke_ruff", lambda args, repo_root: None)
    gaps = check_ruff_format(_payload([_py_file("a.py")]), repo_root=str(tmp_path))
    assert gaps == []  # ruff unavailable (OSError) -> skip silently


# NOTE: No @pytest.mark.integration real-binary test is included. This is consistent
# with the precedent set by all other enrichment scripts (check_python_dependencies.py,
# check_lifecycle_protection_removal.py), which mock subprocess entirely. The real-ruff
# path is exercised during Step 2.5 (make lint-ruff-check lint-ruff-format) and
# Step 8.3 (make lint) as part of the dogfooding gate. If a real-binary test is
# desired in future, confirm CI always has ruff available before adding it.
