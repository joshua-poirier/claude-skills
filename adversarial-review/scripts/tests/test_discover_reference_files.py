from discover_reference_files import discover_reference_files


def _payload(files):
    return {"base_ref": "main", "round": 1, "files": files}


class TestDiscoverReferenceFiles:
    def test_lists_unchanged_siblings_for_new_file(self, tmp_path):
        (tmp_path / "pkg").mkdir()
        (tmp_path / "pkg" / "existing_a.py").write_text("")
        (tmp_path / "pkg" / "existing_b.py").write_text("")
        payload = _payload(
            [
                {
                    "path": "pkg/new_thing.py",
                    "side": "new",
                    "hunks": [],
                    "renamed_from": None,
                    "new_file": True,
                },
            ]
        )
        result = discover_reference_files(payload, str(tmp_path))
        assert result == [
            {
                "new_file": "pkg/new_thing.py",
                "siblings": ["existing_a.py", "existing_b.py"],
                "truncated": False,
            }
        ]

    def test_skips_non_new_files(self, tmp_path):
        (tmp_path / "pkg").mkdir()
        (tmp_path / "pkg" / "modified.py").write_text("")
        payload = _payload(
            [
                {
                    "path": "pkg/modified.py",
                    "side": "new",
                    "hunks": [],
                    "renamed_from": None,
                    "new_file": False,
                },
            ]
        )
        assert discover_reference_files(payload, str(tmp_path)) == []

    def test_excludes_other_diff_files_from_siblings(self, tmp_path):
        (tmp_path / "pkg").mkdir()
        (tmp_path / "pkg" / "also_new.py").write_text("")
        payload = _payload(
            [
                {
                    "path": "pkg/new_thing.py",
                    "side": "new",
                    "hunks": [],
                    "renamed_from": None,
                    "new_file": True,
                },
                {
                    "path": "pkg/also_new.py",
                    "side": "new",
                    "hunks": [],
                    "renamed_from": None,
                    "new_file": True,
                },
            ]
        )
        result = discover_reference_files(payload, str(tmp_path))
        # empty-siblings entries are skipped entirely — expect no entries at all
        assert result == []

    def test_empty_directory_skipped(self, tmp_path):
        (tmp_path / "pkg").mkdir()
        payload = _payload(
            [
                {
                    "path": "pkg/new_thing.py",
                    "side": "new",
                    "hunks": [],
                    "renamed_from": None,
                    "new_file": True,
                },
            ]
        )
        assert discover_reference_files(payload, str(tmp_path)) == []

    def test_missing_directory_skipped(self, tmp_path):
        payload = _payload(
            [
                {
                    "path": "pkg/new_thing.py",
                    "side": "new",
                    "hunks": [],
                    "renamed_from": None,
                    "new_file": True,
                },
            ]
        )
        assert discover_reference_files(payload, str(tmp_path)) == []

    def test_caps_and_flags_truncation(self, tmp_path):
        (tmp_path / "pkg").mkdir()
        for i in range(8):
            (tmp_path / "pkg" / f"f{i}.py").write_text("")
        payload = _payload(
            [
                {
                    "path": "pkg/new_thing.py",
                    "side": "new",
                    "hunks": [],
                    "renamed_from": None,
                    "new_file": True,
                },
            ]
        )
        result = discover_reference_files(payload, str(tmp_path))
        assert len(result[0]["siblings"]) == 5
        assert result[0]["truncated"] is True

    def test_hidden_files_excluded(self, tmp_path):
        (tmp_path / "pkg").mkdir()
        (tmp_path / "pkg" / ".hidden").write_text("")
        payload = _payload(
            [
                {
                    "path": "pkg/new_thing.py",
                    "side": "new",
                    "hunks": [],
                    "renamed_from": None,
                    "new_file": True,
                },
            ]
        )
        assert discover_reference_files(payload, str(tmp_path)) == []

    def test_absolute_path_rejected(self, tmp_path):
        outside = tmp_path.parent / "outside_repo"
        outside.mkdir(exist_ok=True)
        (outside / "secret.txt").write_text("")
        payload = _payload(
            [
                {
                    "path": str(outside / "new_thing.py"),
                    "side": "new",
                    "hunks": [],
                    "renamed_from": None,
                    "new_file": True,
                },
            ]
        )
        assert discover_reference_files(payload, str(tmp_path)) == []

    def test_dot_dot_traversal_rejected(self, tmp_path):
        outside = tmp_path.parent / "outside_repo"
        outside.mkdir(exist_ok=True)
        (outside / "secret.txt").write_text("")
        payload = _payload(
            [
                {
                    "path": f"../{outside.name}/new_thing.py",
                    "side": "new",
                    "hunks": [],
                    "renamed_from": None,
                    "new_file": True,
                },
            ]
        )
        assert discover_reference_files(payload, str(tmp_path)) == []

    def test_malformed_payload_entry_fails_open(self, tmp_path):
        # A non-dict entry in files raises TypeError inside the try block; the
        # handler must fail open to [] per the "never raises" contract.
        assert discover_reference_files({"files": ["not-a-dict"]}, str(tmp_path)) == []

    def test_symlink_escape_rejected(self, tmp_path):
        outside = tmp_path.parent / "outside_repo"
        outside.mkdir(exist_ok=True)
        (outside / "secret.txt").write_text("")
        (tmp_path / "pkg").symlink_to(outside)
        payload = _payload(
            [
                {
                    "path": "pkg/new_thing.py",
                    "side": "new",
                    "hunks": [],
                    "renamed_from": None,
                    "new_file": True,
                },
            ]
        )
        assert discover_reference_files(payload, str(tmp_path)) == []
