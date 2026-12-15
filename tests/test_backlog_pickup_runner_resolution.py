"""backlog-pickup Step 5 finds pickup_runner.py in both marketplace layouts (#826)."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

SKILL = (
    Path(__file__).resolve().parent.parent
    / "backlog"
    / "skills"
    / "backlog-pickup"
    / "SKILL.md"
)
SHELLS = [
    "bash",
    pytest.param(
        "zsh",
        marks=pytest.mark.skipif(
            shutil.which("zsh") is None, reason="zsh not installed"
        ),
    ),
]


def _runner_block() -> str:
    for block in re.findall(
        r"```bash\n(.*?)```", SKILL.read_text(encoding="utf-8"), re.S
    ):
        if "RUNNER=" in block:
            assert "<base_dir>" in block, "runner block has no <base_dir> placeholder"
            return block
    pytest.fail("no bash block with RUNNER= in SKILL.md")


def _resolve(shell: str, base: Path) -> subprocess.CompletedProcess[str]:
    script = _runner_block().replace("<base_dir>", str(base))
    script = script.split("RUN=", 1)[0] + "printf '%s' \"$RUNNER\"\n"
    return subprocess.run(
        [shell, "-c", script], capture_output=True, text=True, check=False
    )


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    return path


@pytest.mark.parametrize("shell", SHELLS)
def test_directory_source_layout(shell: str, tmp_path: Path) -> None:
    base = tmp_path / "backlog" / "skills" / "backlog-pickup"
    base.mkdir(parents=True)
    runner = _touch(tmp_path / "ticket-pickup" / "scripts" / "pickup_runner.py")
    out = _resolve(shell, base)
    assert out.stdout == str(base / "../../../ticket-pickup/scripts/pickup_runner.py")
    assert Path(out.stdout).samefile(runner)


@pytest.mark.parametrize("shell", SHELLS)
def test_cache_layout_picks_newest_version(shell: str, tmp_path: Path) -> None:
    base = (
        tmp_path / "cache" / "mkt" / "backlog" / "1.0.0" / "skills" / "backlog-pickup"
    )
    base.mkdir(parents=True)
    _touch(
        tmp_path
        / "cache"
        / "mkt"
        / "ticket-pickup"
        / "1.2.0"
        / "scripts"
        / "pickup_runner.py"
    )
    newest = _touch(
        tmp_path
        / "cache"
        / "mkt"
        / "ticket-pickup"
        / "1.10.0"
        / "scripts"
        / "pickup_runner.py"
    )
    out = _resolve(shell, base)
    assert out.stdout, "no runner resolved (does this platform's sort support -V?)"
    assert Path(out.stdout).samefile(newest)


@pytest.mark.parametrize("shell", SHELLS)
def test_directory_source_wins_over_cache(shell: str, tmp_path: Path) -> None:
    base = tmp_path / "mkt" / "backlog" / "skills" / "backlog-pickup"
    base.mkdir(parents=True)
    _touch(tmp_path / "mkt" / "ticket-pickup" / "scripts" / "pickup_runner.py")
    _touch(tmp_path / "ticket-pickup" / "9.9.9" / "scripts" / "pickup_runner.py")
    out = _resolve(shell, base)
    assert out.stdout == str(base / "../../../ticket-pickup/scripts/pickup_runner.py")


@pytest.mark.parametrize("shell", SHELLS)
def test_ticket_pickup_without_runner_prints_nothing(
    shell: str, tmp_path: Path
) -> None:
    base = tmp_path / "backlog" / "skills" / "backlog-pickup"
    base.mkdir(parents=True)
    (tmp_path / "ticket-pickup" / "scripts").mkdir(parents=True)
    out = _resolve(shell, base)
    assert out.stdout == ""


@pytest.mark.parametrize("shell", SHELLS)
def test_no_ticket_pickup_is_silent(shell: str, tmp_path: Path) -> None:
    base = tmp_path / "backlog" / "skills" / "backlog-pickup"
    base.mkdir(parents=True)
    out = _resolve(shell, base)
    assert (out.returncode, out.stdout, out.stderr) == (0, "", "")


def _run_block(shell: str, base: Path, path: Path) -> subprocess.CompletedProcess[str]:
    script = _runner_block().replace("<base_dir>", str(base))
    script = script.replace("<path>", str(path)).replace("<N>", "826")
    return subprocess.run(
        [shell, "-c", script], capture_output=True, text=True, check=False
    )


@pytest.mark.parametrize("shell", SHELLS)
def test_run_without_runner_warns_and_does_not_call_python(
    shell: str, tmp_path: Path
) -> None:
    base = tmp_path / "backlog" / "skills" / "backlog-pickup"
    base.mkdir(parents=True)
    (tmp_path / "ws" / ".context" / "runs" / "r-ticket-826-1").mkdir(parents=True)
    out = _run_block(shell, base, tmp_path / "ws")
    assert out.returncode == 0
    assert "WARNING: pickup_runner.py not found" in out.stdout
    assert out.stderr == ""


@pytest.mark.parametrize("shell", SHELLS)
def test_no_run_without_runner_is_silent(shell: str, tmp_path: Path) -> None:
    base = tmp_path / "backlog" / "skills" / "backlog-pickup"
    base.mkdir(parents=True)
    out = _run_block(shell, base, tmp_path / "ws")
    assert (out.returncode, out.stdout, out.stderr) == (0, "", "")


@pytest.mark.parametrize("shell", SHELLS)
def test_run_with_runner_calls_status(shell: str, tmp_path: Path) -> None:
    base = tmp_path / "backlog" / "skills" / "backlog-pickup"
    base.mkdir(parents=True)
    runner = tmp_path / "ticket-pickup" / "scripts" / "pickup_runner.py"
    runner.parent.mkdir(parents=True)
    runner.write_text("import sys\nprint(' '.join(sys.argv[1:]))\n")
    (tmp_path / "ws" / ".context" / "runs" / "r-ticket-826-1").mkdir(parents=True)
    out = _run_block(shell, base, tmp_path / "ws")
    assert out.stdout.startswith("status --run-id r-ticket-826-1 --context-dir ")
