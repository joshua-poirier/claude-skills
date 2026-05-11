import os
import re
import tomllib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from normalize_diff import DiffPayload

# Regex: matches `import X` or `from X import ...` (X must be a bare word, not relative)
_IMPORT_RE = re.compile(
    r"^\s*(?:from\s+([\w]+)\s+import|import\s+([\w]+(?:\s*,\s*[\w]+)*))"
)
# Split comma-separated names in `import a, b, c`
_COMMA_SPLIT_RE = re.compile(r"\s*,\s*")
# PEP 508 package name: letters/digits/dots/hyphens/underscores, must start and end with alphanum
_PKG_NAME_RE = re.compile(r"^([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)")


def extract_python_imports(content_lines: list[str]) -> list[tuple[str, int]]:
    """Return (top_level_module, line_index) for each import statement in content_lines."""
    results: list[tuple[str, int]] = []
    for i, line in enumerate(content_lines):
        m = _IMPORT_RE.match(line)
        if not m:
            continue
        if m.group(1):
            # from X import ...
            results.append((m.group(1), i))
        else:
            # import X, Y, Z
            for name in _COMMA_SPLIT_RE.split(m.group(2).strip()):
                clean = name.strip()
                if clean:
                    results.append((clean, i))
    return results


def normalize_package_name(name: str) -> str:
    """Normalize per PEP 503: lowercase and replace underscores with hyphens."""
    return name.lower().replace("_", "-")


def find_pyproject_toml(file_path: str) -> str | None:
    """
    Walk up from file_path to find the nearest pyproject.toml, stopping at the git root.

    Checks for pyproject.toml before the .git boundary check, so a pyproject.toml
    co-located with .git (the repo root) is still found.
    """
    directory = os.path.dirname(os.path.abspath(file_path))
    while True:
        candidate = os.path.join(directory, "pyproject.toml")
        if os.path.isfile(candidate):
            return candidate
        if os.path.exists(os.path.join(directory, ".git")):
            return None
        parent = os.path.dirname(directory)
        if parent == directory:
            return None
        directory = parent


def _add_dep_name(dep: str, names: set[str]) -> None:
    m = _PKG_NAME_RE.match(dep.strip())
    if m:
        names.add(normalize_package_name(m.group(1)))


def parse_declared_dependencies(pyproject_path: str) -> frozenset[str]:
    """
    Parse all declared dependency names from pyproject.toml, returning normalized names.

    Unions three sources to avoid false positives from test/dev deps:
    - [project.dependencies]
    - [project.optional-dependencies][*] (all groups, e.g. 'test', 'docs' extras)
    - [dependency-groups][*] (PEP 735 / uv, e.g. [dependency-groups] dev = [...])
    """
    try:
        with open(pyproject_path, "rb") as f:
            data = tomllib.load(f)
    except Exception:
        return frozenset()

    names: set[str] = set()

    for dep in data.get("project", {}).get("dependencies", []):
        _add_dep_name(dep, names)

    for group_deps in data.get("project", {}).get("optional-dependencies", {}).values():
        for dep in group_deps:
            _add_dep_name(dep, names)

    for group_deps in data.get("dependency-groups", {}).values():
        for dep in group_deps:
            if isinstance(dep, str):
                _add_dep_name(dep, names)
            # dict entries (e.g. {include-group = "..."}) are group references, not packages

    return frozenset(names)


def _has_supported_dependency_section(pyproject_path: str) -> bool:
    """
    Return True if pyproject.toml contains at least one supported dependency section.

    Supported sections:
    - [project.dependencies]
    - [project.optional-dependencies]
    - [dependency-groups]

    Projects that use only [tool.poetry.dependencies] (Poetry format) will return False,
    allowing callers to skip them to avoid false positives.
    """
    try:
        with open(pyproject_path, "rb") as f:
            data = tomllib.load(f)
    except Exception:
        return False
    project = data.get("project", {})
    return (
        "dependencies" in project
        or "optional-dependencies" in project
        or "dependency-groups" in data
    )


def check_python_dependencies(diff_payload: "DiffPayload") -> list[dict]:
    """
    Scan Python files in the diff for imports absent from the nearest pyproject.toml.

    Checks [project.dependencies], [project.optional-dependencies], and [dependency-groups].
    Import-name to package-name mapping is by normalization only (lowercase, _ -> -);
    packages where the import name differs from the PyPI name (e.g. PIL -> Pillow) will
    not be detected. If no dependency declarations are found in the nearest pyproject.toml
    (e.g. Poetry format), the file is skipped to avoid false positives.

    Returns a list of gap dicts, one per undeclared top-level import.
    """
    stdlib = _get_stdlib_names()
    gaps: list[dict] = []

    for file_entry in diff_payload.get("files", []):
        path: str = file_entry.get("path") or ""
        if not path.endswith(".py") or file_entry.get("side") != "new":
            continue

        pyproject_path = find_pyproject_toml(path)
        if pyproject_path is None:
            continue

        if not _has_supported_dependency_section(pyproject_path):
            # No supported dependency sections found; likely uses an unsupported
            # format (e.g. Poetry). Skip to avoid false positives.
            continue

        declared = parse_declared_dependencies(pyproject_path)

        for hunk in file_entry.get("hunks", []):
            content: list[str] = hunk.get("content", [])
            start_line: int = hunk.get("start_line", 1)
            for module_name, line_offset in extract_python_imports(content):
                if module_name in stdlib:
                    continue
                normalized = normalize_package_name(module_name)
                if normalized not in declared:
                    gaps.append({
                        "importer_file": path,
                        "importer_line": start_line + line_offset,
                        "import_name": module_name,
                        "normalized": normalized,
                        "pyproject_toml": pyproject_path,
                        "severity": "high",
                        "title": f"Import '{normalized}' not declared in {pyproject_path}",
                        "explanation": (
                            f"'{path}' imports '{module_name}' (normalized: '{normalized}') "
                            f"but this package is absent from any dependency section in "
                            f"'{pyproject_path}'. In a non-workspace (installed) environment "
                            f"this causes ModuleNotFoundError at import time."
                        ),
                        "suggestion": (
                            f"Add '{normalized}' (with an appropriate version constraint) to "
                            f"[project.dependencies] in '{pyproject_path}'."
                        ),
                    })
    return gaps


def _get_stdlib_names() -> frozenset[str]:
    import sys
    return frozenset(sys.stdlib_module_names)  # available in Python 3.10+
