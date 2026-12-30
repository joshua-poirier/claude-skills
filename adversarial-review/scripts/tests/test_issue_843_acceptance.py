from pathlib import Path

import pytest
import run_verification


def test_ac2_workflow_change_selects_tests_reading_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_ci.py").write_text(
        "open('.github/ci.yml')\n", encoding="utf-8"
    )
    (tmp_path / "tests/test_other.py").write_text("assert True\n", encoding="utf-8")
    answers = {
        "merge-base": ["abc"],
        "diff": [".github/ci.yml"],
        "ls-files": ["tests/test_ci.py", "tests/test_other.py"],
    }

    def fake_git(_root: Path, *args: str) -> list[str]:
        if args[0] == "ls-files" and "-o" in args:
            return []
        return answers[args[0]]

    monkeypatch.setattr(run_verification, "_git_lines", fake_git)

    cmd = run_verification.targeted_test_command(tmp_path, "main")

    assert cmd is not None
    assert cmd[cmd.index("--") + 1 :] == ["tests/test_ci.py"]
