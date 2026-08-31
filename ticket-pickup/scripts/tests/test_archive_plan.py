import json

from archive_plan import format_part, post_plan, split_plan


def test_split_plan_returns_single_chunk_when_under_limit():
    text = "a" * 100
    assert split_plan(text, max_chars=65000) == [text]


def test_split_plan_splits_on_line_boundaries_when_over_limit():
    line = "x" * 40 + "\n"
    text = line * 10  # 410 chars total
    chunks = split_plan(text, max_chars=100)
    assert len(chunks) > 1
    assert all(len(c) <= 100 for c in chunks)
    assert "".join(chunks) == text  # no content lost


def test_split_plan_never_cuts_a_line_in_half():
    lines = [f"line {i}\n" for i in range(20)]
    text = "".join(lines)
    chunks = split_plan(text, max_chars=50)
    reconstructed = "".join(chunks)
    assert reconstructed == text
    for chunk in chunks:
        assert chunk == "" or chunk.endswith("\n") or chunk == chunks[-1]


def test_split_plan_hard_splits_a_single_oversized_line():
    """ponytail: naive char-split fallback for a single line longer than the
    cap — real plan markdown lines never approach this length in practice."""
    text = "y" * 250
    chunks = split_plan(text, max_chars=100)
    assert len(chunks) == 3
    assert all(len(c) <= 100 for c in chunks)
    assert "".join(chunks) == text


def test_format_part_adds_header():
    result = format_part("chunk content", 2, 3)
    assert result == "Implementation Plan (part 2/3):\n\nchunk content"


class FakeShell:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def __call__(self, cmd):
        self.calls.append(cmd)
        return self.outputs.pop(0)


def test_post_plan_single_comment_when_under_limit(tmp_path):
    plan_path = tmp_path / "plan.md"
    plan_path.write_text("short plan")
    shell = FakeShell(["https://github.com/org/repo/issues/431#issuecomment-1\n"])

    result = post_plan(431, "org/repo", str(plan_path), shell, tmp_dir=str(tmp_path))

    assert result == {
        "status": "success",
        "urls": ["https://github.com/org/repo/issues/431#issuecomment-1"],
    }
    assert shell.calls == [
        [
            "gh",
            "issue",
            "comment",
            "431",
            "--repo",
            "org/repo",
            "--body-file",
            str(plan_path),
        ]
    ]


def test_post_plan_splits_into_part_files_when_over_limit(tmp_path):
    plan_path = tmp_path / "plan.md"
    # Two 81-char lines (162 chars total): each line fits under max_chars=100
    # on its own, but together they don't, so split_plan's line-boundary
    # logic yields exactly 2 chunks (not the single-oversized-line hard-split
    # path, which would yield 3 for a single unbroken 200+-char line).
    plan_path.write_text(("z" * 80 + "\n") * 2)
    shell = FakeShell(
        [
            "https://github.com/org/repo/issues/431#issuecomment-1\n",
            "https://github.com/org/repo/issues/431#issuecomment-2\n",
        ]
    )

    result = post_plan(
        431, "org/repo", str(plan_path), shell, tmp_dir=str(tmp_path), max_chars=100
    )

    assert result["status"] == "success"
    assert len(result["urls"]) == 2
    part1 = tmp_path / "plan-part-1.md"
    part2 = tmp_path / "plan-part-2.md"
    assert part1.exists() and part2.exists()
    assert part1.read_text().startswith("Implementation Plan (part 1/2):\n\n")
    assert part2.read_text().startswith("Implementation Plan (part 2/2):\n\n")
    assert shell.calls[0][-1] == str(part1)
    assert shell.calls[1][-1] == str(part2)


def test_post_plan_fails_soft_on_shell_error(tmp_path):
    plan_path = tmp_path / "plan.md"
    plan_path.write_text("short plan")

    def raising_shell(cmd):
        raise RuntimeError("gh: could not comment")

    result = post_plan(
        431, "org/repo", str(plan_path), raising_shell, tmp_dir=str(tmp_path)
    )

    assert result == {"status": "failed", "error": "gh: could not comment"}


def test_main_exits_0_and_prints_success_json(tmp_path, monkeypatch, capsys):
    import archive_plan as mod

    plan_path = tmp_path / "plan.md"
    plan_path.write_text("short plan")

    def fake_run_shell(cmd):
        return "https://github.com/org/repo/issues/431#issuecomment-1\n"

    monkeypatch.setattr(mod, "_default_run_shell", fake_run_shell)

    rc = mod.main(
        [
            "--ticket",
            "431",
            "--repo",
            "org/repo",
            "--plan-file",
            str(plan_path),
            "--tmp-dir",
            str(tmp_path),
        ]
    )

    assert rc == 0
    outcome = json.loads(capsys.readouterr().out)
    assert outcome["status"] == "success"
    assert outcome["urls"] == ["https://github.com/org/repo/issues/431#issuecomment-1"]


def test_main_exits_1_and_prints_failed_json_on_missing_plan(tmp_path, capsys):
    import archive_plan as mod

    rc = mod.main(
        [
            "--ticket",
            "431",
            "--repo",
            "org/repo",
            "--plan-file",
            str(tmp_path / "does-not-exist.md"),
            "--tmp-dir",
            str(tmp_path),
        ]
    )

    assert rc == 1
    outcome = json.loads(capsys.readouterr().out)
    assert outcome["status"] == "failed"
