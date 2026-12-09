from check_python_dependencies import (
    check_python_dependencies,
    extract_python_imports,
    find_pyproject_toml,
    find_workspace_group_names,
    normalize_package_name,
    parse_declared_dependencies,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _payload(files):
    return {"base_ref": "origin/main", "round": 1, "files": files}


def _py_file(path, content_lines, side="new"):
    return {
        "path": path,
        "side": side,
        # end_line=1 is a sentinel when content_lines is empty
        # (mirrors test_detect_iac.py convention)
        "hunks": [
            {
                "start_line": 1,
                "end_line": max(1, len(content_lines)),
                "content": content_lines,
            }
        ],
        "renamed_from": None,
    }


def _non_py_file(path, content_lines):
    return {
        "path": path,
        "side": "new",
        "hunks": [
            {
                "start_line": 1,
                "end_line": max(1, len(content_lines)),
                "content": content_lines,
            }
        ],
        "renamed_from": None,
    }


# ---------------------------------------------------------------------------
# extract_python_imports
# ---------------------------------------------------------------------------


def test_simple_import():
    assert extract_python_imports(["import requests"]) == [("requests", 0)]


def test_from_import():
    assert extract_python_imports(["from flask import Flask"]) == [("flask", 0)]


def test_relative_import_skipped():
    assert extract_python_imports(["from . import something"]) == []


def test_relative_import_parent_skipped():
    assert extract_python_imports(["from .. import something"]) == []


def test_relative_dotted_import_skipped():
    assert extract_python_imports(["from .utils import helper"]) == []


def test_multi_import_on_one_line():
    result = extract_python_imports(["import os, sys"])
    assert ("os", 0) in result
    assert ("sys", 0) in result


def test_import_with_alias():
    assert extract_python_imports(["import numpy as np"]) == [("numpy", 0)]


def test_from_import_with_alias():
    assert extract_python_imports(["from PIL import Image as Img"]) == [("PIL", 0)]


def test_indented_import():
    result = extract_python_imports(["    import requests"])
    assert result == [("requests", 0)]


def test_commented_import_skipped():
    assert extract_python_imports(["# import requests"]) == []


def test_empty_lines_skipped():
    assert extract_python_imports(["", "   ", "\t"]) == []


def test_line_offset_preserved():
    lines = ["x = 1", "import requests", "y = 2"]
    result = extract_python_imports(lines)
    assert result == [("requests", 1)]


def test_multiple_imports_different_lines():
    lines = ["import requests", "from flask import Flask"]
    result = extract_python_imports(lines)
    assert ("requests", 0) in result
    assert ("flask", 1) in result


def test_future_import_captured():
    result = extract_python_imports(["from __future__ import annotations"])
    assert result == [("__future__", 0)]


def test_from_submodule_import():
    # from X.submodule import Y — should extract top-level package X
    assert extract_python_imports(["from requests.auth import HTTPBasicAuth"]) == [
        ("requests", 0)
    ]


def test_from_deep_submodule_import():
    assert extract_python_imports(["from sqlalchemy.orm.session import Session"]) == [
        ("sqlalchemy", 0)
    ]


def test_import_multi_with_alias():
    # import X as Y, Z — should capture both X and Z
    result = extract_python_imports(["import numpy as np, duckdb"])
    assert ("numpy", 0) in result
    assert ("duckdb", 0) in result


def test_dotted_import_extracts_top_level():
    # import X.Y.Z — only the top-level module is emitted
    assert extract_python_imports(["import google.cloud.storage"]) == [("google", 0)]


def test_dotted_import_two_levels():
    assert extract_python_imports(["import requests.auth"]) == [("requests", 0)]


def test_dotted_import_comma_separated():
    # import a.b, c — must capture both "a" and "c"
    result = extract_python_imports(["import pkg.submodule, other_pkg"])
    assert ("pkg", 0) in result
    assert ("other_pkg", 0) in result


def test_dotted_import_aliased_comma_separated():
    # import a.b as x, c.d as y — must capture both top-level modules
    result = extract_python_imports(["import google.cloud.storage as gcs, boto3"])
    assert ("google", 0) in result
    assert ("boto3", 0) in result


# ---------------------------------------------------------------------------
# normalize_package_name
# ---------------------------------------------------------------------------


def test_already_normalized():
    assert normalize_package_name("requests") == "requests"


def test_uppercase_lowercased():
    assert normalize_package_name("PyYAML") == "pyyaml"


def test_underscores_replaced():
    assert normalize_package_name("substra_storage_duckdb") == "substra-storage-duckdb"


def test_mixed_case_and_underscores():
    assert normalize_package_name("Some_Package_Name") == "some-package-name"


def test_hyphens_kept():
    assert normalize_package_name("my-package") == "my-package"


# ---------------------------------------------------------------------------
# find_pyproject_toml
# ---------------------------------------------------------------------------


def test_finds_pyproject_in_same_directory(tmp_path):
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text("[project]\nname = 'x'\n")
    result = find_pyproject_toml(str(tmp_path / "app.py"))
    assert result == str(pyproject)


def test_finds_pyproject_in_parent(tmp_path):
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text("[project]\nname = 'x'\n")
    nested = tmp_path / "packages" / "cli" / "src" / "app.py"
    result = find_pyproject_toml(str(nested))
    assert result == str(pyproject)


def test_finds_nearest_pyproject(tmp_path):
    root_pyproject = tmp_path / "pyproject.toml"
    root_pyproject.write_text("[project]\nname = 'root'\n")
    pkg_dir = tmp_path / "packages" / "cli"
    pkg_dir.mkdir(parents=True)
    pkg_pyproject = pkg_dir / "pyproject.toml"
    pkg_pyproject.write_text("[project]\nname = 'cli'\n")
    result = find_pyproject_toml(str(pkg_dir / "src" / "app.py"))
    assert result == str(pkg_pyproject)


def test_returns_none_when_no_pyproject(tmp_path):
    result = find_pyproject_toml(str(tmp_path / "src" / "app.py"))
    assert result is None


def test_stops_at_git_root_when_no_pyproject(tmp_path):
    (tmp_path / ".git").mkdir()
    # No pyproject.toml in tmp_path; file is nested inside
    result = find_pyproject_toml(str(tmp_path / "src" / "app.py"))
    assert result is None


def test_returns_pyproject_colocated_with_git_root(tmp_path):
    (tmp_path / ".git").mkdir()
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text("[project]\nname = 'x'\n")
    result = find_pyproject_toml(str(tmp_path / "src" / "app.py"))
    assert result == str(pyproject)


# ---------------------------------------------------------------------------
# parse_declared_dependencies
# ---------------------------------------------------------------------------


def test_parses_bare_names(tmp_path):
    p = tmp_path / "pyproject.toml"
    p.write_text('[project]\ndependencies = ["requests", "flask"]\n')
    result = parse_declared_dependencies(str(p))
    assert "requests" in result
    assert "flask" in result


def test_parses_versioned_deps(tmp_path):
    p = tmp_path / "pyproject.toml"
    p.write_text('[project]\ndependencies = ["requests>=2.0,<3.0", "flask~=2.3"]\n')
    result = parse_declared_dependencies(str(p))
    assert "requests" in result
    assert "flask" in result


def test_parses_extras(tmp_path):
    p = tmp_path / "pyproject.toml"
    p.write_text('[project]\ndependencies = ["requests[security]>=2.0"]\n')
    result = parse_declared_dependencies(str(p))
    assert "requests" in result


def test_normalizes_names(tmp_path):
    p = tmp_path / "pyproject.toml"
    p.write_text('[project]\ndependencies = ["PyYAML>=6.0", "some_package"]\n')
    result = parse_declared_dependencies(str(p))
    assert "pyyaml" in result
    assert "some-package" in result


def test_empty_dependencies(tmp_path):
    p = tmp_path / "pyproject.toml"
    p.write_text("[project]\ndependencies = []\n")
    result = parse_declared_dependencies(str(p))
    assert result == frozenset()


def test_project_table_no_dependencies_key_returns_own_name(tmp_path):
    # PEP 621: [project] with no `dependencies` key is a supported format
    # with zero external deps.
    # The project's own name is always included to suppress self-import false positives.
    p = tmp_path / "pyproject.toml"
    p.write_text('[project]\nname = "mypackage"\nversion = "1.0"\n')
    result = parse_declared_dependencies(str(p))
    assert result is not None  # supported format — not skipped
    assert "mypackage" in result  # own name suppresses self-imports


def test_no_project_section(tmp_path):
    p = tmp_path / "pyproject.toml"
    p.write_text("[tool.ruff]\nline-length = 88\n")
    result = parse_declared_dependencies(str(p))
    assert result is None


def test_invalid_toml_returns_none(tmp_path):
    p = tmp_path / "pyproject.toml"
    p.write_text("not valid toml ][[\n")
    result = parse_declared_dependencies(str(p))
    assert result is None


def test_parses_optional_dependencies(tmp_path):
    p = tmp_path / "pyproject.toml"
    p.write_text(
        '[project]\ndependencies = ["requests"]\n'
        '[project.optional-dependencies]\ntest = ["pytest>=7", "pytest-cov"]\n'
    )
    result = parse_declared_dependencies(str(p))
    assert "requests" in result
    assert "pytest" in result
    assert "pytest-cov" in result


def test_parses_dependency_groups(tmp_path):
    # PEP 735 / uv format
    p = tmp_path / "pyproject.toml"
    p.write_text(
        '[project]\ndependencies = ["requests"]\n'
        '[dependency-groups]\ndev = ["pytest>=7", "ruff"]\n'
    )
    result = parse_declared_dependencies(str(p))
    assert "requests" in result
    assert "pytest" in result
    assert "ruff" in result


def test_dependency_groups_skips_include_entries(tmp_path):
    # {include-group = "..."} entries are group references, not package names
    p = tmp_path / "pyproject.toml"
    p.write_text('[dependency-groups]\ndev = ["pytest", {include-group = "test"}]\n')
    result = parse_declared_dependencies(str(p))
    assert "pytest" in result
    assert "include-group" not in result


# ---------------------------------------------------------------------------
# check_python_dependencies (integration)
# ---------------------------------------------------------------------------


def test_undeclared_import_detected(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    pkg = tmp_path / "packages" / "cli"
    pkg.mkdir(parents=True)
    (pkg / "pyproject.toml").write_text('[project]\ndependencies = ["requests"]\n')

    payload = _payload(
        [_py_file("packages/cli/sync.py", ["import requests", "import duckdb"])]
    )
    gaps = check_python_dependencies(payload)

    assert len(gaps) == 1
    assert gaps[0]["import_name"] == "duckdb"
    assert gaps[0]["normalized"] == "duckdb"
    assert gaps[0]["importer_file"] == "packages/cli/sync.py"
    assert gaps[0]["severity"] == "high"


def test_declared_import_no_gap(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["requests"]\n')

    payload = _payload([_py_file("app.py", ["import requests"])])
    assert check_python_dependencies(payload) == []


def test_stdlib_import_no_gap(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\ndependencies = []\n")

    payload = _payload([_py_file("app.py", ["import os", "import sys", "import json"])])
    assert check_python_dependencies(payload) == []


def test_future_import_no_gap(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\ndependencies = []\n")
    payload = _payload([_py_file("app.py", ["from __future__ import annotations"])])
    assert check_python_dependencies(payload) == []


def test_non_python_file_ignored(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\ndependencies = []\n")

    payload = _payload([_non_py_file("README.md", ["import missing_pkg"])])
    assert check_python_dependencies(payload) == []


def test_deleted_file_ignored(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\ndependencies = []\n")

    payload = _payload([_py_file("app.py", ["import missing_pkg"], side="old")])
    assert check_python_dependencies(payload) == []


def test_no_pyproject_toml_returns_no_gaps(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    payload = _payload([_py_file("src/app.py", ["import requests"])])
    assert check_python_dependencies(payload) == []


def test_multiple_gaps_reported(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\ndependencies = []\n")

    payload = _payload([_py_file("app.py", ["import duckdb", "import polars"])])
    gaps = check_python_dependencies(payload)
    import_names = {g["import_name"] for g in gaps}
    assert import_names == {"duckdb", "polars"}


def test_multiple_hunks_all_checked(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["requests"]\n')
    # Two hunks: first has a declared import, second has an undeclared one
    payload = _payload(
        [
            {
                "path": "app.py",
                "side": "new",
                "hunks": [
                    {"start_line": 1, "end_line": 1, "content": ["import requests"]},
                    {"start_line": 10, "end_line": 10, "content": ["import duckdb"]},
                ],
                "renamed_from": None,
            }
        ]
    )
    gaps = check_python_dependencies(payload)
    assert len(gaps) == 1
    assert gaps[0]["import_name"] == "duckdb"
    assert gaps[0]["importer_line"] == 10


def test_normalized_declared_name_matches_normalized_import(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # PyYAML (declared) and pyyaml (imported) both normalize to pyyaml — they match
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["PyYAML"]\n')
    payload = _payload([_py_file("app.py", ["import pyyaml"])])
    assert check_python_dependencies(payload) == []


def test_import_name_differs_from_pypi_name_is_known_limitation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # PIL is the import name; Pillow is the PyPI name. Simple normalization
    # can't bridge this.
    # Expected behavior: the checker flags PIL as missing (documented
    # false-positive limitation).
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["Pillow"]\n')
    payload = _payload([_py_file("app.py", ["from PIL import Image"])])
    gaps = check_python_dependencies(payload)
    assert len(gaps) == 1
    assert gaps[0]["import_name"] == "PIL"


def test_no_gap_for_dev_dep_in_optional_dependencies(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # pytest lives in [project.optional-dependencies] test — should not be flagged
    (tmp_path / "pyproject.toml").write_text(
        "[project]\ndependencies = []\n"
        '[project.optional-dependencies]\ntest = ["pytest>=7"]\n'
    )
    payload = _payload([_py_file("tests/test_foo.py", ["import pytest"])])
    assert check_python_dependencies(payload) == []


def test_no_gap_for_dev_dep_in_dependency_groups(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # pytest lives in [dependency-groups] dev (uv / PEP 735) — should not be flagged
    (tmp_path / "pyproject.toml").write_text(
        "[project]\ndependencies = []\n"
        '[dependency-groups]\ndev = ["pytest>=7", "ruff"]\n'
    )
    payload = _payload([_py_file("tests/test_foo.py", ["import pytest"])])
    assert check_python_dependencies(payload) == []


def test_relative_import_produces_no_gap(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\ndependencies = []\n")
    payload = _payload(
        [_py_file("pkg/module.py", ["from . import utils", "from .helpers import fmt"])]
    )
    assert check_python_dependencies(payload) == []


def test_gap_references_correct_pyproject(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Root pyproject.toml has requests; packages/cli/pyproject.toml has nothing
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["requests"]\n')
    pkg = tmp_path / "packages" / "cli"
    pkg.mkdir(parents=True)
    (pkg / "pyproject.toml").write_text("[project]\ndependencies = []\n")

    payload = _payload([_py_file("packages/cli/app.py", ["import requests"])])
    gaps = check_python_dependencies(payload)

    assert len(gaps) == 1
    assert "packages/cli/pyproject.toml" in gaps[0]["pyproject_toml"]


def test_empty_files_list():
    assert check_python_dependencies(_payload([])) == []


def test_empty_content_lines(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\ndependencies = []\n")

    payload = _payload([_py_file("app.py", [])])
    assert check_python_dependencies(payload) == []


def test_self_import_not_flagged(tmp_path, monkeypatch):
    # A project importing its own package name should not be flagged as a missing dep
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "mypackage"\ndependencies = []\n'
    )
    payload = _payload(
        [_py_file("src/mypackage/utils.py", ["from mypackage import helpers"])]
    )
    assert check_python_dependencies(payload) == []


def test_self_import_case_insensitive(tmp_path, monkeypatch):
    # Self-import suppression respects PEP 503 normalization (My_Package → my-package)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "My_Package"\ndependencies = []\n'
    )
    payload = _payload([_py_file("src/my_package/module.py", ["import my_package"])])
    assert check_python_dependencies(payload) == []


def test_title_uses_original_import_name(tmp_path, monkeypatch):
    # Title should use the original import name (module_name), not the normalized form
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\ndependencies = []\n")
    payload = _payload([_py_file("app.py", ["from PIL import Image"])])
    gaps = check_python_dependencies(payload)
    assert len(gaps) == 1
    assert "PIL" in gaps[0]["title"]  # original name
    assert "pil" not in gaps[0]["title"]  # normalized form should NOT appear in title


def test_pyproject_toml_path_in_gap_is_relative(tmp_path, monkeypatch):
    # pyproject_toml field must be repo-relative, not an absolute filesystem path
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\ndependencies = []\n")
    payload = _payload([_py_file("app.py", ["import duckdb"])])
    gaps = check_python_dependencies(payload)
    assert len(gaps) == 1
    assert not gaps[0]["pyproject_toml"].startswith("/")
    assert gaps[0]["pyproject_toml"] == "pyproject.toml"


def test_duplicate_import_across_hunks_deduplicated(tmp_path, monkeypatch):
    # Same undeclared import in two hunks must produce only one gap entry
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\ndependencies = []\n")
    payload = _payload(
        [
            {
                "path": "app.py",
                "side": "new",
                "hunks": [
                    {"start_line": 1, "end_line": 1, "content": ["import duckdb"]},
                    {"start_line": 20, "end_line": 20, "content": ["import duckdb"]},
                ],
                "renamed_from": None,
            }
        ]
    )
    gaps = check_python_dependencies(payload)
    assert len(gaps) == 1
    assert gaps[0]["import_name"] == "duckdb"
    assert gaps[0]["importer_line"] == 1  # first occurrence wins


def test_dependencies_string_instead_of_list_skipped(tmp_path, monkeypatch):
    # dependencies = "requests" is valid TOML but invalid PEP 517 — must not
    # iterate characters
    monkeypatch.chdir(tmp_path)
    p = tmp_path / "pyproject.toml"
    p.write_text('[project]\ndependencies = "requests"\n')
    result = parse_declared_dependencies(str(p))
    # Malformed schema — should return empty set (not raise, not add single-char names)
    assert result == frozenset()


# ---------------------------------------------------------------------------
# added-line filtering
# ---------------------------------------------------------------------------


def _hunk_file(path, content, added=None, start_line=10):
    hunk = {
        "start_line": start_line,
        "end_line": start_line + len(content) - 1,
        "content": content,
    }
    if added is not None:
        hunk["added"] = added
    return {"path": path, "side": "new", "hunks": [hunk], "renamed_from": None}


def _pkg(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["requests"]\n')


def test_undeclared_import_on_context_line_gives_no_gap(tmp_path, monkeypatch):
    _pkg(tmp_path, monkeypatch)
    payload = _payload([_hunk_file("a.py", ["import duckdb", "x = 1"], added=[1])])
    assert check_python_dependencies(payload) == []


def test_undeclared_import_on_added_line_reports_line_number(tmp_path, monkeypatch):
    _pkg(tmp_path, monkeypatch)
    payload = _payload([_hunk_file("a.py", ["x = 1", "import duckdb"], added=[1])])
    gaps = check_python_dependencies(payload)
    assert [(g["import_name"], g["importer_line"]) for g in gaps] == [("duckdb", 11)]


def test_hunk_without_added_keeps_reporting_every_import(tmp_path, monkeypatch):
    _pkg(tmp_path, monkeypatch)
    payload = _payload([_hunk_file("a.py", ["import duckdb"])])
    assert len(check_python_dependencies(payload)) == 1


def test_deletion_only_hunk_gives_no_gap(tmp_path, monkeypatch):
    _pkg(tmp_path, monkeypatch)
    payload = _payload([_hunk_file("a.py", ["import duckdb"], added=[])])
    assert check_python_dependencies(payload) == []


def test_new_file_all_lines_added_reports_line_number(tmp_path, monkeypatch):
    _pkg(tmp_path, monkeypatch)
    payload = _payload(
        [
            _hunk_file(
                "a.py", ["import requests", "import duckdb"], added=[0, 1], start_line=1
            )
        ]
    )
    gaps = check_python_dependencies(payload)
    assert [(g["import_name"], g["importer_line"]) for g in gaps] == [("duckdb", 2)]


def test_real_parse_diff_output_reports_only_added_import(tmp_path, monkeypatch):
    from normalize_diff import parse_diff

    _pkg(tmp_path, monkeypatch)
    diff = """\
diff --git a/a.py b/a.py
--- a/a.py
+++ b/a.py
@@ -1,3 +1,4 @@
 import duckdb
+import moto
 x = 1
"""
    gaps = check_python_dependencies(parse_diff(diff, base_ref="origin/main", round=1))
    assert [(g["import_name"], g["importer_line"]) for g in gaps] == [("moto", 2)]


# ---------------------------------------------------------------------------
# uv workspace-root dependency groups for test files
# ---------------------------------------------------------------------------


def _workspace(tmp_path, monkeypatch, root_toml=None):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()
    (tmp_path / "pyproject.toml").write_text(
        root_toml
        or '[tool.uv.workspace]\nmembers = ["packages/*"]\n'
        '[dependency-groups]\ndev = ["moto", "pytest"]\n'
    )
    member = tmp_path / "packages" / "cli"
    member.mkdir(parents=True)
    (member / "pyproject.toml").write_text(
        '[project]\nname = "cli"\ndependencies = ["requests"]\n'
    )


def _new_file(path, content):
    return _hunk_file(path, content, added=list(range(len(content))), start_line=1)


def _imports(gaps):
    return [g["import_name"] for g in gaps]


def test_test_file_accepts_workspace_root_dev_group(tmp_path, monkeypatch):
    _workspace(tmp_path, monkeypatch)
    payload = _payload(
        [_new_file("packages/cli/tests/test_new.py", ["import moto", "import pytest"])]
    )
    assert check_python_dependencies(payload) == []


def test_non_test_file_still_reports_workspace_dev_package(tmp_path, monkeypatch):
    _workspace(tmp_path, monkeypatch)
    payload = _payload([_new_file("packages/cli/src/mod.py", ["import moto"])])
    assert _imports(check_python_dependencies(payload)) == ["moto"]


def test_test_file_importing_undeclared_package_still_reports(tmp_path, monkeypatch):
    _workspace(tmp_path, monkeypatch)
    payload = _payload([_new_file("packages/cli/tests/test_new.py", ["import duckdb"])])
    assert _imports(check_python_dependencies(payload)) == ["duckdb"]


def test_root_without_uv_workspace_is_ignored(tmp_path, monkeypatch):
    _workspace(tmp_path, monkeypatch, root_toml='[dependency-groups]\ndev = ["moto"]\n')
    payload = _payload([_new_file("packages/cli/tests/test_new.py", ["import moto"])])
    assert _imports(check_python_dependencies(payload)) == ["moto"]


def test_malformed_root_pyproject_does_not_raise(tmp_path, monkeypatch):
    _workspace(tmp_path, monkeypatch, root_toml="[tool.uv.workspace\n")
    payload = _payload([_new_file("packages/cli/tests/test_new.py", ["import moto"])])
    assert _imports(check_python_dependencies(payload)) == ["moto"]


def test_workspace_manifest_above_git_root_is_not_used(tmp_path, monkeypatch):
    outer = tmp_path / "outer"
    repo = outer / "repo"
    member = repo / "pkg"
    member.mkdir(parents=True)
    (repo / ".git").mkdir()
    (outer / "pyproject.toml").write_text(
        '[tool.uv.workspace]\nmembers = ["repo/pkg"]\n'
        '[dependency-groups]\ndev = ["moto"]\n'
    )
    (member / "pyproject.toml").write_text(
        '[project]\nname = "pkg"\ndependencies = []\n'
    )
    monkeypatch.chdir(repo)
    payload = _payload([_new_file("pkg/tests/test_x.py", ["import moto"])])
    assert _imports(check_python_dependencies(payload)) == ["moto"]


def test_find_workspace_group_names_without_git_ends_at_filesystem_root(tmp_path):
    member = tmp_path / "a" / "b"
    member.mkdir(parents=True)
    (member / "pyproject.toml").write_text('[project]\nname = "b"\n')
    assert find_workspace_group_names(str(member / "pyproject.toml")) == frozenset()


def test_find_workspace_group_names_skips_when_member_is_git_root(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "b"\n')
    assert find_workspace_group_names(str(tmp_path / "pyproject.toml")) == frozenset()
