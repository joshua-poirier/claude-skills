import os
import re
import sys
import tomllib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from normalize_diff import DiffPayload

# Regex: matches `import X` or `from X import ...` (X must be a bare word, not relative)
# The from-branch allows dots so `from requests.auth import ...` matches (group 1 = "requests.auth").
# The import-branch allows optional `as alias` per token so `import numpy as np, duckdb` is captured.
_IMPORT_RE = re.compile(
    r"^\s*(?:from\s+([\w][\w.]*)\s+import|import\s+([\w]+(?:\s+as\s+\w+)?(?:\s*,\s*[\w]+(?:\s+as\s+\w+)?)*))"
)
# Split comma-separated names in `import a, b, c`
_COMMA_SPLIT_RE = re.compile(r"\s*,\s*")
# PEP 508 package name: letters/digits/dots/hyphens/underscores, must start and end with alphanum
_PKG_NAME_RE = re.compile(r"^([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)")

# stdlib module names — available since Python 3.10
_STDLIB_NAMES: frozenset[str] = frozenset(sys.stdlib_module_names)


def extract_python_imports(content_lines: list[str]) -> list[tuple[str, int]]:
    """Return (top_level_module, line_index) for each import statement in content_lines."""
    results: list[tuple[str, int]] = []
    for i, line in enumerate(content_lines):
        m = _IMPORT_RE.match(line)
        if not m:
            continue
        if m.group(1):
            # from X.sub import ... — take only the top-level package
            results.append((m.group(1).split(".")[0], i))
        else:
            # import X as Y, Z as W — split on commas, strip "as alias" from each token
            for name in _COMMA_SPLIT_RE.split(m.group(2).strip()):
                clean = name.split()[0]  # drop "as alias" if present
                if clean:
                    results.append((clean, i))
    return results


def normalize_package_name(name: str) -> str:
    """Normalize per PEP 503: lowercase and collapse any run of [-_.] to a single hyphen."""
    return re.sub(r"[-_.]+", "-", name).lower()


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


def parse_declared_dependencies(pyproject_path: str) -> frozenset[str] | None:
    """
    Parse all declared dependency names from pyproject.toml, returning normalized names.

    Returns None if the file has no supported dependency sections (e.g. Poetry format),
    indicating the file should be skipped rather than checked with an empty set.

    Unions three sources:
    - [project.dependencies]
    - [project.optional-dependencies][*] (all groups)
    - [dependency-groups][*] (PEP 735 / uv)
    """
    try:
        with open(pyproject_path, "rb") as f:
            data = tomllib.load(f)
    except Exception:
        return None

    project = data.get("project", {})
    dep_groups = data.get("dependency-groups", {})
    # Return None only for truly unsupported formats (e.g. Poetry-only, no [project] table).
    # A [project] table with no `dependencies` key is valid PEP 621 with zero declared deps.
    if not project and not dep_groups:
        return None

    names: set[str] = set()
    raw_deps = project.get("dependencies", [])
    if isinstance(raw_deps, list):
        for dep in raw_deps:
            if isinstance(dep, str):
                _add_dep_name(dep, names)
    opt_deps = project.get("optional-dependencies", {})
    if isinstance(opt_deps, dict):
        for group_deps in opt_deps.values():
            if isinstance(group_deps, list):
                for dep in group_deps:
                    if isinstance(dep, str):
                        _add_dep_name(dep, names)
    if isinstance(dep_groups, dict):
        for group_deps in dep_groups.values():
            if isinstance(group_deps, list):
                for dep in group_deps:
                    if isinstance(dep, str):
                        _add_dep_name(dep, names)
                    # dict entries (e.g. {include-group = "..."}) are group references, not packages
    return frozenset(names)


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
    stdlib = _STDLIB_NAMES
    gaps: list[dict] = []
    seen: set[tuple[str, str]] = set()  # (importer_file, normalized) — dedup across hunks

    for file_entry in diff_payload.get("files", []):
        path: str = file_entry.get("path") or ""
        if not path.endswith(".py") or file_entry.get("side") != "new":
            continue

        pyproject_path = find_pyproject_toml(path)
        if pyproject_path is None:
            continue

        declared = parse_declared_dependencies(pyproject_path)
        if declared is None:
            # No supported dependency sections found; likely uses an unsupported
            # format (e.g. Poetry). Skip to avoid false positives.
            continue

        # Use a repo-relative path in emitted fields so gap payloads are
        # environment-independent (consistent with the rest of the diff payload).
        rel_pyproject = os.path.relpath(pyproject_path)

        for hunk in file_entry.get("hunks", []):
            content: list[str] = hunk.get("content", [])
            start_line: int = hunk.get("start_line", 1)
            for module_name, line_offset in extract_python_imports(content):
                if module_name in stdlib:
                    continue
                normalized = normalize_package_name(module_name)
                key = (path, normalized)
                if normalized not in declared and key not in seen:
                    seen.add(key)
                    gaps.append({
                        "importer_file": path,
                        "importer_line": start_line + line_offset,
                        "import_name": module_name,
                        "normalized": normalized,
                        "pyproject_toml": rel_pyproject,
                        "severity": "high",
                        "title": f"Import '{normalized}' not declared in {rel_pyproject}",
                        "explanation": (
                            f"'{path}' imports '{module_name}' (normalized: '{normalized}') "
                            f"but this package is absent from any dependency section in "
                            f"'{rel_pyproject}'. In a non-workspace (installed) environment "
                            f"this causes ModuleNotFoundError at import time."
                        ),
                        "suggestion": (
                            f"Add '{normalized}' (with an appropriate version constraint) to "
                            f"[project.dependencies] in '{rel_pyproject}'."
                        ),
                    })
    return gaps
