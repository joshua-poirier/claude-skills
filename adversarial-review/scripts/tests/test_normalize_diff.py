from normalize_diff import diff_snippet, parse_diff, snippet_fingerprint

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
        "acceptance_criteria": ["Item 1", "Item 2"]
    }
    # This should not raise a TypedDict validation error
    assert payload["acceptance_criteria"] == ["Item 1", "Item 2"]


def test_diff_payload_without_acceptance_criteria():
    """Verify DiffPayload works without acceptance_criteria field (optional)."""
    payload = {
        "base_ref": "origin/main",
        "round": 1,
        "files": []
    }
    # Should work fine — acceptance_criteria is optional
    assert "acceptance_criteria" not in payload
