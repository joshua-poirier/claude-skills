"""Runs Step 6's real "Link the stack" bash block against a fake `gh`. The fake
mirrors gh's behaviour without the extension: `gh stack` prints an install hint
and exits 0, so exit status alone cannot prove a stack was linked."""

import os
import pathlib
import re
import subprocess

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent / "skills" / "epic-pickup" / "SKILL.md"
).read_text()

STEP6 = SKILL_MD[
    SKILL_MD.index("## Step 6") : SKILL_MD.index("## Drift check against main")
]

URLS = ["https://github.com/o/r/pull/1", "https://github.com/o/r/pull/2"]

FAKE_GH = """#!/bin/sh
case "$1 $2" in
  "extension list") [ -z "$NO_EXT" ] && echo 'gh stack  github/gh-stack  v0.3.0' ;;
  "pr view") case "$3" in */2) echo "${SECOND_STATE:-OPEN}" ;; *) echo OPEN ;; esac ;;
  "stack link") shift 2; echo "$*" >> "$LOG"; exit "${LINK_EXIT:-0}" ;;
esac
exit 0
"""


def _run(tmp_path: pathlib.Path, **env: str) -> tuple[str, str]:
    section = STEP6[STEP6.index("### Link the stack") :]
    snippet = re.search(r"```bash\n(.*?)```", section, re.S).group(1)  # type: ignore[union-attr]
    script = snippet.replace(
        "'<pr_url1>' '<pr_url2>' ...", " ".join(f"'{u}'" for u in URLS)
    )
    gh = tmp_path / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(0o755)
    log = tmp_path / "link.log"
    res = subprocess.run(
        ["bash", "-c", script],
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "LOG": str(log),
            **env,
        },
        capture_output=True,
        text=True,
    )
    return res.stdout, log.read_text() if log.exists() else ""


def test_links_bottom_to_top_without_changing_draft_state(
    tmp_path: pathlib.Path,
) -> None:
    out, log = _run(tmp_path)
    assert "Stack link: linked" in out
    assert log.strip() == f"--base main {URLS[0]} {URLS[1]}"


def test_missing_extension_is_skipped_despite_exit_0(tmp_path: pathlib.Path) -> None:
    out, log = _run(tmp_path, NO_EXT="1")
    assert "Stack link: skipped" in out
    assert "linked" not in out
    assert log == ""


def test_non_open_pr_is_never_relinked(tmp_path: pathlib.Path) -> None:
    out, log = _run(tmp_path, SECOND_STATE="MERGED")
    assert "Stack link: skipped — only 1/2 PRs are open" in out
    assert log == ""


def test_link_failure_reports_exit_code(tmp_path: pathlib.Path) -> None:
    out, _ = _run(tmp_path, LINK_EXIT="9")
    assert "Stack link: skipped — gh stack link exited 9" in out


def test_step6_never_runs_stack_merge() -> None:
    blocks = re.findall(r"```bash\n(.*?)```", STEP6, re.S)
    assert not any("gh stack merge" in b for b in blocks)
    assert "do not run `gh stack merge`" in STEP6
