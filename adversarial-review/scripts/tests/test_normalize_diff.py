import pytest
from normalize_diff import (
    DiffPayload,
    canonical_key,
    count_added_lines,
    diff_snippet,
    extract_shared_symbols,
    parse_diff,
    snippet_fingerprint,
)

SIMPLE_DIFF = """\
diff --git a/src/foo.py b/src/foo.py
index abc1234..def5678 100644
--- a/src/foo.py
+++ b/src/foo.py
@@ -10,4 +10,5 @@ def bar():
 def bar():
     x = 1
+    y = 2
     return x
"""

MULTI_HUNK_DIFF = """\
diff --git a/src/bar.py b/src/bar.py
index aaa..bbb 100644
--- a/src/bar.py
+++ b/src/bar.py
@@ -1,3 +1,4 @@ def first():
 def first():
+    pass
     return 1
@@ -20,3 +21,4 @@ def second():
 def second():
+    pass
     return 2
"""

TWO_FILE_DIFF = """\
diff --git a/src/a.py b/src/a.py
index 111..222 100644
--- a/src/a.py
+++ b/src/a.py
@@ -1,2 +1,3 @@
 line1
+line2
 line3
diff --git a/src/b.py b/src/b.py
index 333..444 100644
--- a/src/b.py
+++ b/src/b.py
@@ -5,2 +5,3 @@
 lineA
+lineB
 lineC
"""

RENAMED_FILE_DIFF = """\
diff --git a/src/old_name.py b/src/new_name.py
similarity index 75%
rename from src/old_name.py
rename to src/new_name.py
index abc..def 100644
--- a/src/old_name.py
+++ b/src/new_name.py
@@ -1,4 +1,5 @@
 def foo():
+    pass
     return 1
"""

DELETED_FILE_DIFF = """\
diff --git a/src/auth.py b/src/auth.py
index 111..222 100644
--- a/src/auth.py
+++ /dev/null
@@ -5,3 +0,0 @@
-if not is_admin(user):
-    return forbidden()
-do_sensitive_thing()
"""


def test_parse_empty_diff():
    result = parse_diff("", base_ref="origin/main", round=1)
    assert result["base_ref"] == "origin/main"
    assert result["round"] == 1
    assert result["files"] == []


def test_parse_single_file_metadata():
    result = parse_diff(SIMPLE_DIFF, base_ref="origin/main", round=1)
    assert len(result["files"]) == 1
    assert result["files"][0]["path"] == "src/foo.py"
    assert result["files"][0]["side"] == "new"


def test_parse_single_file_hunk_count():
    result = parse_diff(SIMPLE_DIFF, base_ref="origin/main", round=1)
    assert len(result["files"][0]["hunks"]) == 1


def test_parse_single_file_hunk_start_line():
    result = parse_diff(SIMPLE_DIFF, base_ref="origin/main", round=1)
    hunk = result["files"][0]["hunks"][0]
    assert hunk["start_line"] == 10


def test_parse_multi_hunk():
    result = parse_diff(MULTI_HUNK_DIFF, base_ref="origin/main", round=1)
    hunks = result["files"][0]["hunks"]
    assert len(hunks) == 2
    assert hunks[0]["start_line"] == 1
    assert hunks[1]["start_line"] == 21


def test_parse_two_files():
    result = parse_diff(TWO_FILE_DIFF, base_ref="origin/main", round=1)
    paths = [f["path"] for f in result["files"]]
    assert "src/a.py" in paths
    assert "src/b.py" in paths


def test_snippet_fingerprint_basic():
    fp = snippet_fingerprint(["def foo():", "    return 1"])
    assert fp.startswith("sha1:")
    assert len(fp) == 45  # "sha1:" (5) + 40 hex chars


def test_snippet_fingerprint_whitespace_insensitive():
    fp1 = snippet_fingerprint(["def foo():", "    return 1"])
    fp2 = snippet_fingerprint(["def foo():  ", "\treturn 1"])
    assert fp1 == fp2


def test_snippet_fingerprint_content_sensitive():
    fp1 = snippet_fingerprint(["def foo():", "    return 1"])
    fp2 = snippet_fingerprint(["def bar():", "    return 2"])
    assert fp1 != fp2


def test_canonical_key_format():
    key = canonical_key("src/foo.py", "logic-error", "sha1:abc123")
    assert key.startswith("sha1:")
    assert len(key) == 45  # "sha1:" (5) + 40 hex chars


def test_canonical_key_deterministic():
    key1 = canonical_key("src/foo.py", "logic-error", "sha1:abc123")
    key2 = canonical_key("src/foo.py", "logic-error", "sha1:abc123")
    assert key1 == key2


def test_canonical_key_matches_manual_sha1():
    import hashlib

    file, category, fingerprint = "src/foo.py", "logic-error", "sha1:abc123"
    expected = (
        "sha1:"
        + hashlib.sha1(
            f"{file}|{category}|{fingerprint}".encode(), usedforsecurity=False
        ).hexdigest()
    )
    assert canonical_key(file, category, fingerprint) == expected


def test_canonical_key_sensitive_to_each_input():
    base = canonical_key("src/foo.py", "logic-error", "sha1:abc123")
    assert base != canonical_key("src/bar.py", "logic-error", "sha1:abc123")
    assert base != canonical_key("src/foo.py", "security", "sha1:abc123")
    assert base != canonical_key("src/foo.py", "logic-error", "sha1:def456")


def test_diff_snippet_extracts_lines():
    payload = parse_diff(SIMPLE_DIFF, base_ref="origin/main", round=1)
    lines = diff_snippet(payload, "src/foo.py", start_line=10, end_line=12)
    assert isinstance(lines, list)
    assert len(lines) > 0


def test_diff_snippet_missing_file_returns_empty():
    payload = parse_diff(SIMPLE_DIFF, base_ref="origin/main", round=1)
    lines = diff_snippet(payload, "src/nonexistent.py", start_line=1, end_line=5)
    assert lines == []


def test_snippet_fingerprint_empty_lines():
    """Empty/whitespace-only lines are ignored in fingerprint computation."""
    fp1 = snippet_fingerprint(["def foo():", "    return 1"])
    fp2 = snippet_fingerprint(["def foo():", "", "    return 1", "   "])
    assert fp1 == fp2


def test_parse_deleted_file_uses_old_path_and_side():
    result = parse_diff(DELETED_FILE_DIFF, base_ref="origin/main", round=1)
    assert len(result["files"]) == 1
    deleted = result["files"][0]
    assert deleted["path"] == "src/auth.py"
    assert deleted["side"] == "old"
    assert len(deleted["hunks"]) == 1
    assert deleted["hunks"][0]["start_line"] == 5
    assert deleted["hunks"][0]["end_line"] == 7


def test_parse_renamed_file_records_old_path():
    result = parse_diff(RENAMED_FILE_DIFF, base_ref="origin/main", round=1)
    assert len(result["files"]) == 1
    renamed = result["files"][0]
    assert renamed["path"] == "src/new_name.py"
    assert renamed["side"] == "new"
    assert renamed["renamed_from"] == "src/old_name.py"


def test_parse_non_renamed_file_has_no_renamed_from():
    result = parse_diff(SIMPLE_DIFF, base_ref="origin/main", round=1)
    assert result["files"][0].get("renamed_from") is None


def test_diff_snippet_extracts_deleted_lines():
    payload = parse_diff(DELETED_FILE_DIFF, base_ref="origin/main", round=1)
    lines = diff_snippet(payload, "src/auth.py", start_line=5, end_line=7)
    assert lines == [
        "if not is_admin(user):",
        "    return forbidden()",
        "do_sensitive_thing()",
    ]


def test_diff_payload_with_acceptance_criteria():
    """Verify DiffPayload can include acceptance_criteria field."""
    payload = {
        "base_ref": "origin/main",
        "round": 1,
        "files": [],
        "acceptance_criteria": ["Item 1", "Item 2"],
    }
    # This should not raise a TypedDict validation error
    assert payload["acceptance_criteria"] == ["Item 1", "Item 2"]


def test_diff_payload_without_acceptance_criteria():
    """Verify DiffPayload works without acceptance_criteria field (optional)."""
    payload: dict[str, object] = {"base_ref": "origin/main", "round": 1, "files": []}
    # Should work fine — acceptance_criteria is optional
    assert "acceptance_criteria" not in payload


SHARED_PATH_DIFF = """\
diff --git a/sync.py b/sync.py
index 111..222 100644
--- a/sync.py
+++ b/sync.py
@@ -1,1 +1,2 @@
+    store = DuckDBDataStore("data/bronze.db")
diff --git a/run.py b/run.py
index 333..444 100644
--- a/run.py
+++ b/run.py
@@ -1,1 +1,2 @@
+    extract_rows("data/bronze.db", output)
"""

SHARED_CONFIG_DIFF = """\
diff --git a/sync.py b/sync.py
index 111..222 100644
--- a/sync.py
+++ b/sync.py
@@ -1,1 +1,2 @@
+    store = DuckDBDataStore(str(settings.duckdb_path))
diff --git a/run.py b/run.py
index 333..444 100644
--- a/run.py
+++ b/run.py
@@ -1,1 +1,2 @@
+    extract_rows(settings.duckdb_path, output)
"""

SINGLE_FILE_REPEATED_DIFF = """\
diff --git a/sync.py b/sync.py
index 111..222 100644
--- a/sync.py
+++ b/sync.py
@@ -1,1 +1,3 @@
+    store = DuckDBDataStore("data/bronze.db")
+    extract_rows("data/bronze.db", output)
"""

DISTINCT_PATHS_DIFF = """\
diff --git a/a.py b/a.py
index 111..222 100644
--- a/a.py
+++ b/a.py
@@ -1,1 +1,2 @@
+    open("data/alpha.db")
diff --git a/b.py b/b.py
index 333..444 100644
--- a/b.py
+++ b/b.py
@@ -1,1 +1,2 @@
+    open("data/beta.db")
"""

SHARED_URL_DIFF = """\
diff --git a/a.py b/a.py
index 111..222 100644
--- a/a.py
+++ b/a.py
@@ -1,1 +1,2 @@
+    url = "https://api.example.com/data.json"
diff --git a/b.py b/b.py
index 333..444 100644
--- a/b.py
+++ b/b.py
@@ -1,1 +1,2 @@
+    endpoint = "https://api.example.com/data.json"
"""


def test_extract_shared_symbols_empty_diff():
    payload = parse_diff("", base_ref="origin/main", round=1)
    assert extract_shared_symbols(payload) == []


def test_extract_shared_symbols_no_shared_path():
    payload = parse_diff(DISTINCT_PATHS_DIFF, base_ref="origin/main", round=1)
    assert extract_shared_symbols(payload) == []


def test_extract_shared_symbols_same_file_not_flagged():
    payload = parse_diff(SINGLE_FILE_REPEATED_DIFF, base_ref="origin/main", round=1)
    assert extract_shared_symbols(payload) == []


def test_extract_shared_symbols_detects_path_literal():
    payload = parse_diff(SHARED_PATH_DIFF, base_ref="origin/main", round=1)
    symbols = extract_shared_symbols(payload)
    assert len(symbols) == 1
    assert symbols[0]["value"] == "data/bronze.db"
    assert symbols[0]["kind"] == "path_literal"
    assert set(symbols[0]["files"]) == {"run.py", "sync.py"}


def test_extract_shared_symbols_path_literal_note_contains_value():
    payload = parse_diff(SHARED_PATH_DIFF, base_ref="origin/main", round=1)
    symbols = extract_shared_symbols(payload)
    assert "data/bronze.db" in symbols[0]["note"]


def test_extract_shared_symbols_detects_config_attribute():
    payload = parse_diff(SHARED_CONFIG_DIFF, base_ref="origin/main", round=1)
    symbols = extract_shared_symbols(payload)
    config_syms = [s for s in symbols if s["kind"] == "variable_reference"]
    assert len(config_syms) == 1
    assert config_syms[0]["value"] == "settings.duckdb_path"
    assert set(config_syms[0]["files"]) == {"run.py", "sync.py"}


def test_extract_shared_symbols_config_note_contains_value():
    payload = parse_diff(SHARED_CONFIG_DIFF, base_ref="origin/main", round=1)
    symbols = extract_shared_symbols(payload)
    config_syms = [s for s in symbols if s["kind"] == "variable_reference"]
    assert "settings.duckdb_path" in config_syms[0]["note"]


def test_extract_shared_symbols_url_not_flagged():
    """URLs with '://' must not be flagged as path literals.

    The fixture uses a URL ending in .json so _PATH_LITERAL_RE would otherwise
    match — the :// guard is what prevents it.
    """
    payload = parse_diff(SHARED_URL_DIFF, base_ref="origin/main", round=1)
    symbols = extract_shared_symbols(payload)
    assert symbols == []


SELF_PREFIXED_CONFIG_DIFF = """\
diff --git a/sync.py b/sync.py
index 111..222 100644
--- a/sync.py
+++ b/sync.py
@@ -1,1 +1,2 @@
+    store = DuckDBDataStore(str(self.settings.duckdb_path))
diff --git a/run.py b/run.py
index 333..444 100644
--- a/run.py
+++ b/run.py
@@ -1,1 +1,2 @@
+    extract_rows(settings.duckdb_path, output)
"""


def test_extract_shared_symbols_self_prefix_deduplication():
    """self.settings.x and settings.x must deduplicate to the same symbol."""
    payload = parse_diff(SELF_PREFIXED_CONFIG_DIFF, base_ref="origin/main", round=1)
    symbols = extract_shared_symbols(payload)
    config_syms = [s for s in symbols if s["kind"] == "variable_reference"]
    assert len(config_syms) == 1
    assert config_syms[0]["value"] == "settings.duckdb_path"
    assert set(config_syms[0]["files"]) == {"run.py", "sync.py"}


def test_extract_shared_symbols_none_path_skipped():
    """Files with path=None must be skipped without raising."""
    payload: DiffPayload = {
        "base_ref": "origin/main",
        "round": 1,
        "files": [
            {
                "path": None,
                "side": "old",
                "hunks": [
                    {
                        "start_line": 1,
                        "end_line": 1,
                        "content": ['    x = "data/foo.db"'],
                    }
                ],
                "renamed_from": None,
            },
            {
                "path": "b.py",
                "side": "new",
                "hunks": [
                    {
                        "start_line": 1,
                        "end_line": 1,
                        "content": ['    x = "data/foo.db"'],
                    }
                ],
                "renamed_from": None,
            },
        ],
    }
    symbols = extract_shared_symbols(payload)
    assert symbols == []


def test_extract_shared_symbols_slash_in_extension_not_matched():
    """Path literals with a slash in the extension segment must not be matched."""
    diff = """\
diff --git a/a.py b/a.py
index 111..222 100644
--- a/a.py
+++ b/a.py
@@ -1,1 +1,2 @@
+    path = "foo/bar.py/baz"
diff --git a/b.py b/b.py
index 333..444 100644
--- a/b.py
+++ b/b.py
@@ -1,1 +1,2 @@
+    path = "foo/bar.py/baz"
"""
    payload = parse_diff(diff, base_ref="origin/main", round=1)
    symbols = extract_shared_symbols(payload)
    assert symbols == []


def test_diff_payload_shared_symbols_optional():
    """DiffPayload works with and without shared_symbols (NotRequired field)."""
    payload_without: DiffPayload = {
        "base_ref": "origin/main",
        "round": 1,
        "files": [],
    }
    assert "shared_symbols" not in payload_without
    payload_with: DiffPayload = {
        "base_ref": "origin/main",
        "round": 1,
        "files": [],
        "shared_symbols": [
            {
                "value": "data/foo.db",
                "kind": "path_literal",
                "files": ["a.py", "b.py"],
                "note": "...",
            }
        ],
    }
    assert len(payload_with["shared_symbols"]) == 1


def test_extract_shared_symbols_deleted_file_skipped():
    """Files with side='old' (deleted) must not contribute to shared symbols."""
    payload: DiffPayload = {
        "base_ref": "origin/main",
        "round": 1,
        "files": [
            {
                "path": "deleted.py",
                "side": "old",
                "hunks": [
                    {
                        "start_line": 1,
                        "end_line": 1,
                        "content": ['    x = "data/bronze.db"'],
                    }
                ],
                "renamed_from": None,
            },
            {
                "path": "live.py",
                "side": "new",
                "hunks": [
                    {
                        "start_line": 1,
                        "end_line": 1,
                        "content": ['    x = "data/bronze.db"'],
                    }
                ],
                "renamed_from": None,
            },
        ],
    }
    symbols = extract_shared_symbols(payload)
    assert symbols == []


NEW_FILE_DIFF = """\
diff --git a/src/new.py b/src/new.py
new file mode 100644
index 0000000..abc1234
--- /dev/null
+++ b/src/new.py
@@ -0,0 +1,3 @@
+import os
+
+x = 1
"""

DELETION_DIFF = """\
diff --git a/src/gone.py b/src/gone.py
deleted file mode 100644
index abc1234..0000000
--- a/src/gone.py
+++ /dev/null
@@ -1,2 +0,0 @@
-line1
-line2
"""

# An added line whose own content starts with '+' renders as '++...' in unified
# diff. It must be counted as one addition and NOT confused with the '+++ ' header.
PLUS_CONTENT_DIFF = """\
diff --git a/src/calc.py b/src/calc.py
index aaa..bbb 100644
--- a/src/calc.py
+++ b/src/calc.py
@@ -1,2 +1,3 @@
 a = 1
++++ this is a banner comment
 b = 2
"""


def test_count_added_lines_simple():
    assert count_added_lines(SIMPLE_DIFF) == 1


def test_count_added_lines_multi_hunk():
    assert count_added_lines(MULTI_HUNK_DIFF) == 2


def test_count_added_lines_two_files():
    assert count_added_lines(TWO_FILE_DIFF) == 2


def test_count_added_lines_new_file():
    assert count_added_lines(NEW_FILE_DIFF) == 3


def test_parse_new_file_sets_new_file_marker():
    result = parse_diff(NEW_FILE_DIFF, base_ref="origin/main", round=1)
    assert len(result["files"]) == 1
    assert result["files"][0]["new_file"] is True


def test_parse_modified_file_new_file_marker_falsy():
    result = parse_diff(SIMPLE_DIFF, base_ref="origin/main", round=1)
    assert not result["files"][0].get("new_file")


def test_count_added_lines_deletion_only():
    assert count_added_lines(DELETION_DIFF) == 0


def test_count_added_lines_empty():
    assert count_added_lines("") == 0


def test_count_added_lines_ignores_plus_header_counts_plus_content():
    # The '+++ b/src/calc.py' header is not counted; the '++++ banner' content line is.
    assert count_added_lines(PLUS_CONTENT_DIFF) == 1


MODE_CHANGE_DIFF = """\
diff --git a/foo b/foo
old mode 100644
new mode 100755
"""

BINARY_DIFF = """\
diff --git a/foo.bin b/foo.bin
index abc1234..def5678 100644
Binary files a/foo.bin and b/foo.bin differ
"""


def test_count_added_lines_mode_change_only():
    assert count_added_lines(MODE_CHANGE_DIFF) == 0


def test_count_added_lines_binary_file():
    assert count_added_lines(BINARY_DIFF) == 0


def _one_file_diff(old: str, new: str, body: str) -> str:
    return (
        f"diff --git a/x b/x\nindex 1..2 100644\n--- {old}\n+++ {new}\n"
        f"@@ -1 +1,2 @@\n{body}"
    )


@pytest.mark.parametrize(
    "old,new,expected",
    [
        ("a/a b.py\t", "b/a b.py\t", "a b.py"),
        ('"a/q\\"x.py"', '"b/q\\"x.py"', 'q"x.py'),
        ('"a/caf\\303\\251.py"', '"b/caf\\303\\251.py"', "caf\u00e9.py"),
        ('"a/b\\\\c\\td.py"', '"b/b\\\\c\\td.py"', "b\\c\td.py"),
        ('"a/bad\\3x\\377.py"', '"b/bad\\3x\\377.py"', "bad\\3x\ufffd.py"),
        ("a/plain.py", "b/plain.py", "plain.py"),
    ],
)
def test_parse_diff_decodes_header_paths(old: str, new: str, expected: str) -> None:
    payload = parse_diff(_one_file_diff(old, new, " keep\n+add\n"), "base", 1)
    assert payload["files"][0]["path"] == expected


def test_parse_diff_rename_with_spaces_keeps_both_paths() -> None:
    diff = _one_file_diff("a/old name.py\t", "b/new name.py\t", " keep\n+add\n")
    entry = parse_diff(diff, "base", 1)["files"][0]
    assert (entry["path"], entry["renamed_from"]) == ("new name.py", "old name.py")


def test_parse_diff_added_and_deleted_dev_null_with_quoted_name() -> None:
    added = _one_file_diff("/dev/null", '"b/q\\"x.py"', "+one\n+two\n")
    entry = parse_diff(added, "base", 1)["files"][0]
    assert (entry["path"], entry["new_file"]) == ('q"x.py', True)
    deleted = (
        'diff --git "a/q\\"x.py" b/x\n--- "a/q\\"x.py"\n+++ /dev/null\n'
        "@@ -1 +0,0 @@\n-gone\n"
    )
    entry = parse_diff(deleted, "base", 1)["files"][0]
    assert (entry["path"], entry["side"]) == ('q"x.py', "old")


@pytest.mark.parametrize("sep", ["\x0c", "\u2028", "\x0b", "\x1c", "\x85", "\r"])
def test_parse_diff_does_not_split_on_unicode_line_separators(sep: str) -> None:
    body = f" keep{sep}tail\n+add{sep}diff --git a/z b/z\n"
    payload = parse_diff(_one_file_diff("a/x", "b/x", body), "base", 1)
    assert [f["path"] for f in payload["files"]] == ["x"]
    assert payload["files"][0]["hunks"][0]["content"] == [
        f"keep{sep}tail",
        f"add{sep}diff --git a/z b/z",
    ]


def test_count_added_lines_does_not_split_on_unicode_line_separators() -> None:
    body = " keep\n+add\x0c+not a new line\n+two\u2028+nor this\n"
    assert count_added_lines(_one_file_diff("a/x", "b/x", body)) == 2


def test_parse_diff_newline_terminated_diff_has_no_phantom_line() -> None:
    payload = parse_diff(_one_file_diff("a/x", "b/x", " keep\n+add\n"), "base", 1)
    assert payload["files"][0]["hunks"][0]["content"] == ["keep", "add"]
    assert payload["files"][0]["hunks"][0]["end_line"] == 2


def test_parse_records_added_offsets_in_new_side_hunk():
    result = parse_diff(SIMPLE_DIFF, base_ref="origin/main", round=1)
    hunk = result["files"][0]["hunks"][0]
    assert hunk["content"] == ["def bar():", "    x = 1", "    y = 2", "    return x"]
    assert hunk["added"] == [2]


def test_parse_added_is_empty_for_deletion_only_hunk():
    diff = """\
diff --git a/a.py b/a.py
--- a/a.py
+++ b/a.py
@@ -1,2 +1,1 @@
 keep
-gone
"""
    hunk = parse_diff(diff, base_ref="origin/main", round=1)["files"][0]["hunks"][0]
    assert hunk["added"] == []
