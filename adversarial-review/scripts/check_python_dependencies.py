import os
import re
import sys
import tomllib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from normalize_diff import DiffPayload

# Regex: matches `import X` or `from X import ...`
# from-branch: allows dots (group 1 = "requests.auth" for
#   `from requests.auth import ...`).
# import-branch: allows dotted names and optional `as alias` per comma-separated token
#   so `import google.cloud.storage as gcs, boto3` captures both tokens correctly.
_IMPORT_RE = re.compile(
    r"^\s*(?:"
    r"from\s+([\w][\w.]*)\s+import"
    r"|"
    r"import\s+([\w]+(?:\.[\w]+)*(?:\s+as\s+[\w]+)?(?:\s*,\s*[\w]+(?:\.[\w]+)*(?:\s+as\s+[\w]+)?)*)"
    r")"
)
# Split comma-separated names in `import a, b, c`
_COMMA_SPLIT_RE = re.compile(r"\s*,\s*")
# PEP 508 package name: letters/digits/dots/hyphens/underscores, must start and end
# with alphanum
_PKG_NAME_RE = re.compile(r"^([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)")

# Path components marking a test file, whose imports may come from the uv
# workspace root's dev groups
_TEST_DIRS = frozenset({"tests", "test"})

# stdlib module names — available since Python 3.10
_STDLIB_NAMES: frozenset[str] = frozenset(sys.stdlib_module_names)


def extract_python_imports(content_lines: list[str]) -> list[tuple[str, int]]:
    """Return (top_level_module, line_index) per import statement in content_lines."""
    results: list[tuple[str, int]] = []
    for i, line in enumerate(content_lines):
        m = _IMPORT_RE.match(line)
        if not m:
            continue
        if m.group(1):
            # from X.sub import ... — take only the top-level package
            results.append((m.group(1).split(".")[0], i))
        else:
            # import X.Y as Z, A.B — split on commas, strip alias, take top-level module
            for name in _COMMA_SPLIT_RE.split(m.group(2).strip()):
                clean = name.split()[0]  # drop "as alias" suffix if present
                top_level = clean.split(".")[0]  # take top-level from dotted name
                if top_level:
                    results.append((top_level, i))
    return results


def normalize_package_name(name: str) -> str:
    """Normalize per PEP 503: lowercase, collapse any run of [-_.] to one hyphen."""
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
    # Return None only for truly unsupported formats (e.g. Poetry-only, no [project]
    # table). A [project] table with no `dependencies` key is valid PEP 621 with zero
    # declared deps.
    if not project and not dep_groups:
        return None

    names: set[str] = set()
    # Include the project's own name so self-imports are not flagged as missing deps.
    own_name = project.get("name", "")
    if isinstance(own_name, str) and own_name:
        names.add(normalize_package_name(own_name))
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
    _add_dependency_group_names(dep_groups, names)
    return frozenset(names)


def _add_dependency_group_names(dep_groups: object, names: set[str]) -> None:
    if not isinstance(dep_groups, dict):
        return
    for group_deps in dep_groups.values():
        if isinstance(group_deps, list):
            for dep in group_deps:
                if isinstance(dep, str):
                    _add_dep_name(dep, names)
                # dict entries (e.g. {include-group = "..."}) are group
                # references, not packages


def find_workspace_group_names(pyproject_path: str) -> frozenset[str]:
    """
    Return the [dependency-groups] names of the uv workspace root above pyproject_path.

    Walks up from the member directory's parent to the first pyproject.toml with
    [tool.uv.workspace], never past the directory holding .git. Unreadable or malformed
    candidates are skipped. Returns an empty set when no workspace root is found.
    """
    member_dir = os.path.dirname(os.path.abspath(pyproject_path))
    if os.path.exists(os.path.join(member_dir, ".git")):
        return frozenset()
    directory = os.path.dirname(member_dir)
    while True:
        candidate = os.path.join(directory, "pyproject.toml")
        try:
            with open(candidate, "rb") as f:
                data = tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError):
            data = {}
        if "workspace" in data.get("tool", {}).get("uv", {}):
            names: set[str] = set()
            _add_dependency_group_names(data.get("dependency-groups", {}), names)
            return frozenset(names)
        parent = os.path.dirname(directory)
        if os.path.exists(os.path.join(directory, ".git")) or parent == directory:
            return frozenset()
        directory = parent


def check_python_dependencies(diff_payload: "DiffPayload") -> list[dict]:
    """
    Scan Python files in the diff for imports absent from the nearest pyproject.toml.

    Checks [project.dependencies], [project.optional-dependencies], and
    [dependency-groups]. Only imports on added lines are reported (hunks carrying
    an `added` index list); files under a tests/ or test/ directory also accept the
    [dependency-groups] of the uv workspace root.
    Import-name to package-name mapping is by normalization only (lowercase, _ -> -);
    packages where the import name differs from the PyPI name (e.g. PIL -> Pillow) will
    not be detected. If no dependency declarations are found in the nearest
    pyproject.toml (e.g. Poetry format), the file is skipped to avoid false positives.

    Returns a list of gap dicts, one per undeclared top-level import.
    """
    stdlib = _STDLIB_NAMES
    gaps: list[dict] = []
    # (importer_file, normalized) — dedup across hunks
    seen: set[tuple[str, str]] = set()
    # Per-call caches: many Python files share a pyproject.toml; avoid re-walking and
    # re-parsing for each file.
    _dir_to_pyproject: dict[str, str | None] = {}  # abs dir  → abs pyproject path
    # abs path → declared names
    _pyproject_to_declared: dict[str, frozenset[str] | None] = {}
    # abs path → workspace-root group names
    _pyproject_to_workspace_groups: dict[str, frozenset[str]] = {}

    for file_entry in diff_payload.get("files", []):
        path: str = file_entry.get("path") or ""
        if not path.endswith(".py") or file_entry.get("side") != "new":
            continue

        file_dir = os.path.dirname(os.path.abspath(path))
        if file_dir not in _dir_to_pyproject:
            _dir_to_pyproject[file_dir] = find_pyproject_toml(path)
        pyproject_path = _dir_to_pyproject[file_dir]
        if pyproject_path is None:
            continue

        if pyproject_path not in _pyproject_to_declared:
            _pyproject_to_declared[pyproject_path] = parse_declared_dependencies(
                pyproject_path
            )
        declared = _pyproject_to_declared[pyproject_path]
        if declared is None:
            # No supported dependency sections found; likely uses an unsupported
            # format (e.g. Poetry). Skip to avoid false positives.
            continue

        if _TEST_DIRS.intersection(path.split("/")[:-1]):
            if pyproject_path not in _pyproject_to_workspace_groups:
                _pyproject_to_workspace_groups[pyproject_path] = (
                    find_workspace_group_names(pyproject_path)
                )
            declared = declared | _pyproject_to_workspace_groups[pyproject_path]

        # Use a repo-relative path in emitted fields so gap payloads are
        # environment-independent (consistent with the rest of the diff payload).
        rel_pyproject = os.path.relpath(pyproject_path)

        for hunk in file_entry.get("hunks", []):
            content: list[str] = hunk.get("content", [])
            start_line: int = hunk.get("start_line", 1)
            added = hunk.get("added")
            for module_name, line_offset in extract_python_imports(content):
                if module_name in stdlib:
                    continue
                if added is not None and line_offset not in added:
                    continue
                normalized = normalize_package_name(module_name)
                key = (path, normalized)
                if normalized not in declared and key not in seen:
                    seen.add(key)
                    title = f"Import '{module_name}' not declared in {rel_pyproject}"
                    explanation = (
                        f"'{path}' imports '{module_name}' "
                        f"(normalized: '{normalized}') "
                        f"but this package is absent from any dependency section in "
                        f"'{rel_pyproject}'. In a non-workspace (installed) "
                        f"environment "
                        f"this causes ModuleNotFoundError at import time."
                    )
                    suggestion = (
                        f"Declare the distribution that provides '{module_name}' in "
                        f"the "
                        f"appropriate dependency section of '{rel_pyproject}'. "
                        f"Note: the import name ('{module_name}') may differ from the "
                        f"PyPI "
                        f"distribution name — verify the correct package name before "
                        f"adding."
                    )
                    gaps.append(
                        {
                            "importer_file": path,
                            "importer_line": start_line + line_offset,
                            "import_name": module_name,
                            "normalized": normalized,
                            "pyproject_toml": rel_pyproject,
                            "severity": "high",
                            "title": title,
                            "explanation": explanation,
                            "suggestion": suggestion,
                        }
                    )
    return gaps
