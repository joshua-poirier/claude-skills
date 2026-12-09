"""Drives epic_runner._link with a fake `gh`. The fake mirrors gh's behaviour
without the extension: `gh stack` prints an install hint and exits 0, so exit
status alone cannot prove a stack was linked."""

import pathlib

import epic_runner

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent / "skills" / "epic-pickup" / "SKILL.md"
).read_text()

URLS = ["https://github.com/o/r/pull/1", "https://github.com/o/r/pull/2"]


class FakeGh:
    def __init__(
        self, ext: bool = True, second_state: str = "OPEN", link_exit: int = 0
    ) -> None:
        self.ext, self.second_state, self.link_exit = ext, second_state, link_exit
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str]) -> str:
        self.calls.append(cmd)
        if cmd[1:3] == ["pr", "view"]:
            return self.second_state if cmd[3].endswith("/2") else "OPEN"
        if cmd[1:3] == ["extension", "list"]:
            return "gh stack  github/gh-stack  v0.3.0\n" if self.ext else ""
        if cmd[1:3] == ["stack", "link"] and self.link_exit:
            raise RuntimeError(f"Command {cmd} failed (exit {self.link_exit}): boom")
        return ""

    def links(self) -> list[list[str]]:
        return [c for c in self.calls if c[1:3] == ["stack", "link"]]


def test_links_bottom_to_top_without_changing_draft_state() -> None:
    gh = FakeGh()
    assert epic_runner._link(URLS, gh) == "Stack link: linked"
    assert gh.links() == [["gh", "stack", "link", "--base", "main", *URLS]]


def test_missing_extension_is_skipped_despite_exit_0() -> None:
    gh = FakeGh(ext=False)
    out = epic_runner._link(URLS, gh)
    assert out.startswith("Stack link: skipped — extension missing")
    assert gh.links() == []


def test_non_open_pr_is_never_relinked() -> None:
    gh = FakeGh(second_state="MERGED")
    assert "only 1/2 PRs are open" in epic_runner._link(URLS, gh)
    assert gh.links() == []


def test_link_failure_reports_exit_code() -> None:
    out = epic_runner._link(URLS, FakeGh(link_exit=9))
    assert "Stack link: skipped — gh stack link exited 9" in out


def test_step6_never_runs_stack_merge() -> None:
    gh = FakeGh()
    epic_runner._link(URLS, gh)
    for c in gh.calls:
        if "stack" in c:
            assert c[c.index("stack") + 1 :][:1] != ["merge"]
    assert "gh stack merge" not in SKILL_MD
