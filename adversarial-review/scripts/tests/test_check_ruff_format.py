from pathlib import Path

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
        "hunks": [{"start_line": start_line, "end_line": start_line, "content": ["x = 1"]}],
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
