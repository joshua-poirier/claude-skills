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
