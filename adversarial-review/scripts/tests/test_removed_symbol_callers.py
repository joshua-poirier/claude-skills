import subprocess
from unittest.mock import MagicMock, patch

from removed_symbol_callers import find_removed_symbol_callers

_DIFF_MODIFIED = """diff --git a/pkg/lib.py b/pkg/lib.py
index abc..def 100644
--- a/pkg/lib.py
+++ b/pkg/lib.py
@@ -1,5 +1,3 @@
-def public_thing():
-    return 1
 def other():
     return 2
"""

_DIFF_DELETED = """diff --git a/pkg/old.py b/pkg/old.py
deleted file mode 100644
index abc..000
--- a/pkg/old.py
+++ /dev/null
@@ -1,2 +0,0 @@
-def gone():
-    pass
"""

_DIFF_PRIVATE_ONLY = """diff --git a/pkg/lib.py b/pkg/lib.py
index abc..def 100644
--- a/pkg/lib.py
+++ b/pkg/lib.py
@@ -1,2 +0,0 @@
-def _private():
-    pass
"""

_DIFF_SIGNATURE_CHANGE = """diff --git a/pkg/lib.py b/pkg/lib.py
index abc..def 100644
--- a/pkg/lib.py
+++ b/pkg/lib.py
@@ -1,4 +1,4 @@
-def public_thing(a):
+def public_thing(a, b):
     return 1
-async def fetch_thing():
+    pass
"""

_DIFF_NON_PYTHON = """diff --git a/pkg/lib.rs b/pkg/lib.rs
index abc..def 100644
--- a/pkg/lib.rs
+++ b/pkg/lib.rs
@@ -1,1 +0,0 @@
-fn public_thing() {}
"""


class TestFindRemovedSymbolCallers:
    def test_empty_diff_returns_empty(self):
        assert find_removed_symbol_callers("", "/repo") == []

    def test_non_string_returns_empty(self):
        assert find_removed_symbol_callers(None, "/repo") == []

    @patch("removed_symbol_callers.subprocess.run")
    def test_finds_caller_in_unchanged_file(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout="other/caller.py:10:    result = public_thing()\n",
        )
        result = find_removed_symbol_callers(_DIFF_MODIFIED, "/repo")
        assert result == [
            {
                "symbol": "public_thing",
                "removed_from": "pkg/lib.py",
                "callers": [
                    {
                        "file": "other/caller.py",
                        "line": 10,
                        "text": "result = public_thing()",
                    }
                ],
                "truncated": False,
            }
        ]

    @patch("removed_symbol_callers.subprocess.run")
    def test_no_remaining_callers_omits_symbol(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=1, stdout=""
        )  # git grep: no matches
        assert find_removed_symbol_callers(_DIFF_MODIFIED, "/repo") == []

    @patch("removed_symbol_callers.subprocess.run")
    def test_excludes_callers_in_diff_files(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout=(
                "pkg/lib.py:4:    x = public_thing()\n"
                "other/caller.py:1:    public_thing()\n"
            ),
        )
        result = find_removed_symbol_callers(_DIFF_MODIFIED, "/repo")
        assert result[0]["callers"] == [
            {"file": "other/caller.py", "line": 1, "text": "public_thing()"}
        ]

    @patch("removed_symbol_callers.subprocess.run")
    def test_handles_pure_file_deletion(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0, stdout="other/caller.py:2:    gone()\n"
        )
        result = find_removed_symbol_callers(_DIFF_DELETED, "/repo")
        assert result == [
            {
                "symbol": "gone",
                "removed_from": "pkg/old.py",
                "callers": [{"file": "other/caller.py", "line": 2, "text": "gone()"}],
                "truncated": False,
            }
        ]

    @patch("removed_symbol_callers.subprocess.run")
    def test_signature_change_not_reported_as_removal(self, mock_run):
        # `-def public_thing(a):` + `+def public_thing(a, b):` in the same file
        # is a signature edit, not a removal; `async def fetch_thing` IS removed
        # (no matching + line) and must be detected despite the async prefix.
        mock_run.return_value = MagicMock(
            returncode=0, stdout="other/caller.py:3:    await fetch_thing()\n"
        )
        result = find_removed_symbol_callers(_DIFF_SIGNATURE_CHANGE, "/repo")
        assert [r["symbol"] for r in result] == ["fetch_thing"]

    def test_private_symbol_ignored(self):
        assert find_removed_symbol_callers(_DIFF_PRIVATE_ONLY, "/repo") == []

    def test_non_python_file_ignored(self):
        assert find_removed_symbol_callers(_DIFF_NON_PYTHON, "/repo") == []

    @patch("removed_symbol_callers.subprocess.run")
    def test_git_not_found_returns_empty(self, mock_run):
        mock_run.side_effect = FileNotFoundError()
        assert find_removed_symbol_callers(_DIFF_MODIFIED, "/repo") == []

    @patch("removed_symbol_callers.subprocess.run")
    def test_timeout_returns_empty(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="git", timeout=10)
        assert find_removed_symbol_callers(_DIFF_MODIFIED, "/repo") == []

    @patch("removed_symbol_callers.subprocess.run")
    def test_caps_and_flags_truncated_callers(self, mock_run):
        stdout = "".join(f"other/f{i}.py:{i}:    public_thing()\n" for i in range(15))
        mock_run.return_value = MagicMock(returncode=0, stdout=stdout)
        result = find_removed_symbol_callers(_DIFF_MODIFIED, "/repo")
        assert len(result[0]["callers"]) == 10
        assert result[0]["truncated"] is True

    @patch("removed_symbol_callers.subprocess.run")
    def test_uses_provided_changed_paths_instead_of_deriving(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout=(
                "pkg/lib.py:4:    x = public_thing()\n"
                "other/caller.py:1:    public_thing()\n"
            ),
        )
        result = find_removed_symbol_callers(
            _DIFF_MODIFIED, "/repo", changed_paths={"pkg/lib.py"}
        )
        assert result[0]["callers"] == [
            {"file": "other/caller.py", "line": 1, "text": "public_thing()"}
        ]

    @patch("removed_symbol_callers.subprocess.run")
    def test_non_set_changed_paths_fails_open(self, mock_run):
        # changed_paths as a list (not a set) breaks `changed_files | {removed_from}`
        # with TypeError inside the try block; the outer handler must still fail
        # open to [] per the "never raises" contract, not propagate the error.
        mock_run.return_value = MagicMock(
            returncode=0, stdout="other/caller.py:10:    result = public_thing()\n"
        )
        result = find_removed_symbol_callers(
            _DIFF_MODIFIED, "/repo", changed_paths=["pkg/lib.py"]
        )
        assert result == []

    @patch("removed_symbol_callers.subprocess.run")
    def test_caps_number_of_symbols_processed(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0, stdout="other/caller.py:1:    x()\n"
        )
        diff_text = "".join(
            f"diff --git a/pkg/m{i}.py b/pkg/m{i}.py\n"
            f"index abc..def 100644\n--- a/pkg/m{i}.py\n+++ b/pkg/m{i}.py\n"
            f"@@ -1,1 +0,0 @@\n-def sym{i}():\n    pass\n"
            for i in range(25)
        )
        find_removed_symbol_callers(diff_text, "/repo")
        assert mock_run.call_count == 20  # _MAX_SYMBOLS cap, not all 25 removed symbols
