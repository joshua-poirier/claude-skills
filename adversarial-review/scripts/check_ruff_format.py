import re
import subprocess  # nosec B404
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from normalize_diff import DiffPayload


def _ci_configures_ruff_format(repo_root: Path) -> bool:
    """True if any GitHub Actions workflow file references `ruff format`."""
    workflows_dir = repo_root / ".github" / "workflows"
    if not workflows_dir.is_dir():
        return False
    for pattern in ("*.yml", "*.yaml"):
        for wf in sorted(workflows_dir.glob(pattern)):
            try:
                text = wf.read_text(encoding="utf-8")
            except OSError:
                continue
            if "ruff format" in text:
                return True
    return False


def _makefile_configures_ruff_format(repo_root: Path) -> bool:
    """True if the Makefile invokes `ruff format` (the space discriminates the
    command from a hyphenated target name such as `lint-ruff-format:`)."""
    makefile = repo_root / "Makefile"
    if not makefile.is_file():
        return False
    try:
        text = makefile.read_text(encoding="utf-8")
    except OSError:
        return False
    return "ruff format" in text


def _pyproject_configures_ruff_format(repo_root: Path) -> bool:
    """True if pyproject.toml declares a [tool.ruff.format] table."""
    pyproject = repo_root / "pyproject.toml"
    if not pyproject.is_file():
        return False
    try:
        text = pyproject.read_text(encoding="utf-8")
    except OSError:
        return False
    return "[tool.ruff.format]" in text


def detect_ruff_format_gate(repo_root: Path) -> bool:
    """Return True if ruff formatting is configured as a CI gate.

    Heuristic, in order of preference (any single match enables):
    1. A GitHub Actions workflow references `ruff format`.
    2. The Makefile invokes `ruff format`.
    3. pyproject.toml declares a [tool.ruff.format] table.
    """
    return (
        _ci_configures_ruff_format(repo_root)
        or _makefile_configures_ruff_format(repo_root)
        or _pyproject_configures_ruff_format(repo_root)
    )


def check_ruff_format(diff_payload, repo_root="."):  # replaced in Task 2
    return []
