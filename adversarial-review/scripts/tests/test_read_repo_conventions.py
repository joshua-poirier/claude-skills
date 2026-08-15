from read_repo_conventions import _MAX_CHARS, read_repo_conventions


class TestReadRepoConventions:
    def test_reads_claude_md(self, tmp_path):
        (tmp_path / "CLAUDE.md").write_text("# Conventions\nUse tabs.")
        result = read_repo_conventions(str(tmp_path))
        assert result == {
            "path": "CLAUDE.md",
            "content": "# Conventions\nUse tabs.",
            "truncated": False,
        }

    def test_missing_file_returns_none(self, tmp_path):
        assert read_repo_conventions(str(tmp_path)) is None

    def test_directory_named_claude_md_returns_none(self, tmp_path):
        (tmp_path / "CLAUDE.md").mkdir()
        assert read_repo_conventions(str(tmp_path)) is None

    def test_truncates_oversized_file(self, tmp_path):
        (tmp_path / "CLAUDE.md").write_text("x" * (_MAX_CHARS + 500))
        result = read_repo_conventions(str(tmp_path))
        assert result["truncated"] is True
        assert len(result["content"]) == _MAX_CHARS
