from changelog_checker import parse_changelog, extract_module_names


MINIMAL_CHANGELOG = """
## [Unreleased]

### Removed

- `foo.bar` module deleted
- `foo.baz` module deleted
"""

CHANGELOG_WITH_MULTIPLE_SECTIONS = """
## [Unreleased]

### Added

- New widget

### Removed

- `alpha.beta` removed

### Changed

- Something changed

## [1.0.0]

### Removed

- Old stuff
"""

CHANGELOG_NO_UNRELEASED = """
## [1.0.0]

### Removed

- `foo.bar` removed
"""

CHANGELOG_NO_REMOVED = """
## [Unreleased]

### Added

- Something new
"""

CHANGELOG_UNRELEASED_NO_BRACKET = """
## Unreleased

### Removed

- `no.bracket` removed
"""


def test_parse_changelog_basic():
    result = parse_changelog(MINIMAL_CHANGELOG)
    assert result == ["`foo.bar` module deleted", "`foo.baz` module deleted"]


def test_parse_changelog_stops_at_next_h2():
    result = parse_changelog(CHANGELOG_WITH_MULTIPLE_SECTIONS)
    assert result == ["`alpha.beta` removed"]


def test_parse_changelog_no_unreleased_returns_empty():
    result = parse_changelog(CHANGELOG_NO_UNRELEASED)
    assert result == []


def test_parse_changelog_no_removed_section_returns_empty():
    result = parse_changelog(CHANGELOG_NO_REMOVED)
    assert result == []


def test_parse_changelog_empty_string_returns_empty():
    result = parse_changelog("")
    assert result == []


def test_parse_changelog_accepts_unreleased_without_brackets():
    result = parse_changelog(CHANGELOG_UNRELEASED_NO_BRACKET)
    assert result == ["`no.bracket` removed"]


CHANGELOG_H4_INSIDE_REMOVED = """
## [Unreleased]

### Removed

- `real.removal` deleted

#### Details

- Some sub-bullet detail
"""


def test_parse_changelog_ignores_items_under_h4():
    result = parse_changelog(CHANGELOG_H4_INSIDE_REMOVED)
    assert result == ["`real.removal` deleted"]


def test_extract_module_names_single():
    items = ["`foo.bar` module was deleted"]
    assert extract_module_names(items) == ["foo.bar"]


def test_extract_module_names_multiple_in_one_item():
    items = ["`foo.bar` and `foo.baz` both removed"]
    assert sorted(extract_module_names(items)) == ["foo.bar", "foo.baz"]


def test_extract_module_names_multiple_items():
    items = ["`alpha.beta` deleted", "`gamma.delta` removed"]
    assert extract_module_names(items) == ["alpha.beta", "gamma.delta"]


def test_extract_module_names_ignores_single_segment():
    # Single-segment identifiers (no dot) are NOT module paths
    items = ["`factories` removed"]
    assert extract_module_names(items) == []


def test_extract_module_names_ignores_urls():
    items = ["`https://example.com` removed"]
    assert extract_module_names(items) == []


def test_extract_module_names_empty():
    assert extract_module_names([]) == []


def test_extract_module_names_ignores_trailing_dot():
    items = ["`foo.bar.` removed"]
    assert extract_module_names(items) == []


from changelog_checker import extract_entrypoint_groups


def test_extract_entrypoint_groups_quoted_after_keyword():
    items = ['the `substra.data_store` entry-point group was retired']
    assert extract_entrypoint_groups(items) == ["substra.data_store"]


def test_extract_entrypoint_groups_underscore_variant():
    items = ['entry_point group `my.plugin` removed']
    assert extract_entrypoint_groups(items) == ["my.plugin"]


def test_extract_entrypoint_groups_no_keyword():
    # Dotted name without entry-point context → not an entry-point
    items = ['`foo.bar` module deleted']
    assert extract_entrypoint_groups(items) == []


def test_extract_entrypoint_groups_multiple_items():
    items = [
        '`foo.ep` entry-point group retired',
        'unrelated item',
        'entry point `bar.ep` removed',
    ]
    assert extract_entrypoint_groups(items) == ["foo.ep", "bar.ep"]


def test_extract_entrypoint_groups_empty():
    assert extract_entrypoint_groups([]) == []


from unittest.mock import patch, MagicMock
from changelog_checker import check_module_still_exists, check_entrypoint_still_registered


def _make_run(stdout: str, returncode: int = 0):
    m = MagicMock()
    m.stdout = stdout
    m.returncode = returncode
    return m


def test_check_module_still_exists_returns_message_when_found():
    with patch("changelog_checker.subprocess.run") as mock_run:
        mock_run.return_value = _make_run("foo/bar.py\n")
        result = check_module_still_exists("foo.bar")
    assert result is not None
    assert "foo.bar" in result
    assert "foo/bar.py" in result


def test_check_module_still_exists_returns_none_when_absent():
    with patch("changelog_checker.subprocess.run") as mock_run:
        mock_run.return_value = _make_run("")
        result = check_module_still_exists("foo.bar")
    assert result is None


def test_check_module_still_exists_handles_subprocess_error():
    with patch("changelog_checker.subprocess.run", side_effect=OSError()):
        result = check_module_still_exists("foo.bar")
    assert result is None


def test_check_entrypoint_still_registered_returns_message_when_found():
    grep_output = 'storage/duckdb/pyproject.toml:[project.entry-points."substra.data_store"]'
    with patch("changelog_checker.subprocess.run") as mock_run:
        mock_run.return_value = _make_run(grep_output, returncode=0)
        result = check_entrypoint_still_registered("substra.data_store")
    assert result is not None
    assert "substra.data_store" in result
    assert "storage/duckdb/pyproject.toml" in result


def test_check_entrypoint_still_registered_returns_none_when_absent():
    with patch("changelog_checker.subprocess.run") as mock_run:
        mock_run.return_value = _make_run("", returncode=1)
        result = check_entrypoint_still_registered("substra.data_store")
    assert result is None


def test_check_entrypoint_still_registered_handles_subprocess_error():
    with patch("changelog_checker.subprocess.run", side_effect=OSError()):
        result = check_entrypoint_still_registered("my.group")
    assert result is None


import os
from changelog_checker import run_changelog_checks


SAMPLE_CHANGELOG = """
## [Unreleased]

### Removed

- `mypackage.utils` module deleted
- the `mypackage.plugins` entry-point group was retired
"""


def test_run_changelog_checks_returns_empty_when_no_changelog(tmp_path):
    orig = os.getcwd()
    os.chdir(tmp_path)
    try:
        result = run_changelog_checks([])
        assert result == []
    finally:
        os.chdir(orig)


def test_run_changelog_checks_reads_root_changelog(tmp_path):
    (tmp_path / "CHANGELOG.md").write_text(SAMPLE_CHANGELOG)
    orig = os.getcwd()
    os.chdir(tmp_path)
    try:
        with patch("changelog_checker.check_module_still_exists", return_value=None), \
             patch("changelog_checker.check_entrypoint_still_registered", return_value=None):
            result = run_changelog_checks([])
        assert result == []
    finally:
        os.chdir(orig)


def test_run_changelog_checks_detects_module_inconsistency(tmp_path):
    (tmp_path / "CHANGELOG.md").write_text(SAMPLE_CHANGELOG)
    orig = os.getcwd()
    os.chdir(tmp_path)
    try:
        with patch("changelog_checker.check_module_still_exists",
                   return_value="CHANGELOG claims `mypackage.utils` was removed, but git still tracks: mypackage/utils.py"), \
             patch("changelog_checker.check_entrypoint_still_registered", return_value=None):
            result = run_changelog_checks([])
        assert len(result) == 1
        assert "mypackage.utils" in result[0]
    finally:
        os.chdir(orig)


def test_run_changelog_checks_detects_entrypoint_inconsistency(tmp_path):
    (tmp_path / "CHANGELOG.md").write_text(SAMPLE_CHANGELOG)
    orig = os.getcwd()
    os.chdir(tmp_path)
    try:
        with patch("changelog_checker.check_module_still_exists", return_value=None), \
             patch("changelog_checker.check_entrypoint_still_registered",
                   return_value="CHANGELOG claims `mypackage.plugins` entry-point group was retired, but still registered in: pyproject.toml"):
            result = run_changelog_checks([])
        assert len(result) == 1
        assert "mypackage.plugins" in result[0]
    finally:
        os.chdir(orig)


def test_run_changelog_checks_uses_changes_md_fallback(tmp_path):
    (tmp_path / "CHANGES.md").write_text(SAMPLE_CHANGELOG)
    orig = os.getcwd()
    os.chdir(tmp_path)
    try:
        with patch("changelog_checker.check_module_still_exists", return_value=None), \
             patch("changelog_checker.check_entrypoint_still_registered", return_value=None):
            result = run_changelog_checks([])
        assert result == []
    finally:
        os.chdir(orig)


def test_run_changelog_checks_uses_diff_file_when_no_root(tmp_path):
    """If no root CHANGELOG, use a CHANGELOG.md that appears in the diff file list."""
    subdir = tmp_path / "sub"
    subdir.mkdir()
    (subdir / "CHANGELOG.md").write_text(SAMPLE_CHANGELOG)
    orig = os.getcwd()
    os.chdir(tmp_path)
    try:
        with patch("changelog_checker.check_module_still_exists", return_value=None), \
             patch("changelog_checker.check_entrypoint_still_registered", return_value=None):
            result = run_changelog_checks(["sub/CHANGELOG.md"])
        assert result == []
    finally:
        os.chdir(orig)


def test_run_changelog_checks_silently_handles_read_error(tmp_path):
    orig = os.getcwd()
    os.chdir(tmp_path)
    try:
        # No CHANGELOG.md exists; diff_file_paths points to a non-existent file
        result = run_changelog_checks(["nonexistent/CHANGELOG.md"])
        assert result == []
    finally:
        os.chdir(orig)


def test_run_changelog_checks_skips_module_check_for_entrypoint_names(tmp_path):
    (tmp_path / "CHANGELOG.md").write_text(SAMPLE_CHANGELOG)
    orig = os.getcwd()
    os.chdir(tmp_path)
    try:
        with patch("changelog_checker.check_module_still_exists") as mock_mod, \
             patch("changelog_checker.check_entrypoint_still_registered", return_value=None):
            mock_mod.return_value = None
            run_changelog_checks([])
        called_with = [call.args[0] for call in mock_mod.call_args_list]
        assert "mypackage.plugins" not in called_with
        assert "mypackage.utils" in called_with
    finally:
        os.chdir(orig)
