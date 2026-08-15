import json
import pathlib
import subprocess
import sys
from datetime import datetime

import pytest
from init_run import (
    InitRunError,
    build_run_config,
    ensure_gitignored,
    init_run,
    parse_overrides,
)


def test_defaults_are_none_or_false():
    ns = parse_overrides("")
    assert ns.base is None
    assert ns.no_comment is False
    assert ns.max_rounds is None
    assert ns.reviewers is None
    assert ns.dry_run is False
    assert ns.strict_head is False
    assert ns.post_implementation_review is False
    assert ns.no_post_implementation_review is False


def test_parses_all_flags():
    ns = parse_overrides(
        "--base origin/develop --no-comment --max-rounds 3 "
        "--reviewers generalist,security --dry-run --strict-head "
        "--post-implementation-review"
    )
    assert ns.base == "origin/develop"
    assert ns.no_comment is True
    assert ns.max_rounds == 3
    assert ns.reviewers == "generalist,security"
    assert ns.dry_run is True
    assert ns.strict_head is True
    assert ns.post_implementation_review is True


def test_no_post_implementation_review_flag():
    ns = parse_overrides("--no-post-implementation-review")
    assert ns.no_post_implementation_review is True


def test_missing_base_ref_raises_fm1(tmp_path: pathlib.Path):
    def run_shell(cmd: list[str]) -> str:
        raise RuntimeError("git rev-parse --verify failed")

    overrides = parse_overrides("--base origin/ghost")
    with pytest.raises(InitRunError) as exc:
        build_run_config(
            overrides,
            config_path=str(tmp_path / ".adversarial-review.yaml"),
            run_shell=run_shell,
        )
    assert "origin/ghost" in str(exc.value)
    assert "not found locally" in str(exc.value)


def test_verify_ref_call_has_end_of_options_before_untrusted_base_ref(
    tmp_path: pathlib.Path,
):
    # Regression test: a config-supplied base_ref starting with "-" must not be
    # parsed as a git flag (argument injection, CWE-88). --end-of-options must
    # appear before base_ref in the argv passed to run_shell.
    calls: list[list[str]] = []

    def run_shell(cmd: list[str]) -> str:
        calls.append(cmd)
        return ""

    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  base_ref: '--show-toplevel'\n")
    overrides = parse_overrides("")
    build_run_config(overrides, config_path=str(config_file), run_shell=run_shell)

    assert calls == [
        ["git", "rev-parse", "--verify", "--end-of-options", "--show-toplevel"]
    ]


def test_both_post_impl_flags_no_wins_and_warns():
    overrides = parse_overrides(
        "--post-implementation-review --no-post-implementation-review"
    )
    config = build_run_config(
        overrides,
        config_path="/nonexistent/.adversarial-review.yaml",
        run_shell=lambda cmd: "",
    )
    assert config["post_implementation_review"] is False
    assert config["warning"] == (
        "Warning: both --post-implementation-review and "
        "--no-post-implementation-review were passed; "
        "--no-post-implementation-review takes precedence."
    )


def test_defaults_from_missing_config():
    overrides = parse_overrides("")
    config = build_run_config(
        overrides,
        config_path="/nonexistent/.adversarial-review.yaml",
        run_shell=lambda cmd: "",
    )
    assert config["base_ref"] == "origin/main"
    assert config["mode"] == "apply"
    assert config["publish_summary"] == "auto"
    assert config["max_rounds"] == 3
    assert config["reviewers"] is None
    assert config["strict_head"] is False
    assert config["post_implementation_review"] is True
    assert config["warning"] is None


def test_max_rounds_zero_is_respected():
    overrides = parse_overrides("--max-rounds 0")
    config = build_run_config(
        overrides,
        config_path="/nonexistent/.adversarial-review.yaml",
        run_shell=lambda cmd: "",
    )
    assert config["max_rounds"] == 0


def test_reviewers_flag_splits_on_comma():
    overrides = parse_overrides("--reviewers generalist,security")
    config = build_run_config(
        overrides,
        config_path="/nonexistent/.adversarial-review.yaml",
        run_shell=lambda cmd: "",
    )
    assert config["reviewers"] == ["generalist", "security"]


def test_no_comment_forces_publish_never():
    overrides = parse_overrides("--no-comment")
    config = build_run_config(
        overrides,
        config_path="/nonexistent/.adversarial-review.yaml",
        run_shell=lambda cmd: "",
    )
    assert config["publish_summary"] == "never"


def test_dry_run_sets_mode():
    overrides = parse_overrides("--dry-run")
    config = build_run_config(
        overrides,
        config_path="/nonexistent/.adversarial-review.yaml",
        run_shell=lambda cmd: "",
    )
    assert config["mode"] == "dry-run"


def test_ensure_gitignored_appends_when_absent(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".gitignore").write_text("node_modules/\n")
    ensure_gitignored()
    assert ".adversarial-review/" in (tmp_path / ".gitignore").read_text().splitlines()


def test_ensure_gitignored_noop_when_present(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".gitignore").write_text(".adversarial-review/\n")
    ensure_gitignored()
    content: str = (tmp_path / ".gitignore").read_text()
    assert content.count(".adversarial-review/") == 1


def test_ensure_gitignored_creates_file_when_missing(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    ensure_gitignored()
    assert ".adversarial-review/" in (tmp_path / ".gitignore").read_text()


def test_init_run_wipes_stale_state_and_writes_run_json(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    stale_dir: pathlib.Path = tmp_path / ".adversarial-review"
    stale_dir.mkdir()
    (stale_dir / "ledger.json").write_text("stale")

    def run_shell(cmd: list[str]) -> str:
        if cmd[:2] == ["git", "rev-parse"] and cmd[-1] == "HEAD":
            return "deadbeef"
        if cmd[:2] == ["git", "rev-parse"]:
            return "origin/main"
        raise AssertionError(f"unexpected command: {cmd}")

    config = init_run(
        "",
        config_path=str(tmp_path / ".adversarial-review.yaml"),
        run_shell=run_shell,
        now=lambda: datetime(2026, 8, 12, 0, 0, 0),
    )

    assert not (stale_dir / "ledger.json").exists()
    run_json = json.loads((tmp_path / ".adversarial-review" / "run.json").read_text())
    assert run_json["run_id"] == "20260812T000000"
    assert run_json["head_sha"] == "deadbeef"
    assert run_json["current_round"] == 1
    assert config["run_id"] == run_json["run_id"]
    assert ".adversarial-review/" in (tmp_path / ".gitignore").read_text()


def test_init_run_does_not_wipe_when_base_ref_verify_fails(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    stale_dir: pathlib.Path = tmp_path / ".adversarial-review"
    stale_dir.mkdir()
    (stale_dir / "ledger.json").write_text("stale")

    def run_shell(cmd: list[str]) -> str:
        if cmd[:3] == ["git", "rev-parse", "--verify"]:
            raise RuntimeError("git rev-parse --verify failed")
        raise AssertionError(f"unexpected command: {cmd}")

    with pytest.raises(InitRunError):
        init_run(
            "",
            config_path=str(tmp_path / ".adversarial-review.yaml"),
            run_shell=run_shell,
            now=lambda: datetime(2026, 8, 12, 0, 0, 0),
        )

    assert (stale_dir / "ledger.json").read_text() == "stale"


def test_init_run_resolves_paths_against_repo_root_not_cwd(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Regression test: all filesystem side effects must resolve against the
    # explicit repo_root, not the process's CWD, even when they differ.
    other_cwd: pathlib.Path = tmp_path / "elsewhere"
    other_cwd.mkdir()
    monkeypatch.chdir(other_cwd)
    repo_root: pathlib.Path = tmp_path / "repo"
    repo_root.mkdir()

    def run_shell(cmd: list[str]) -> str:
        if cmd[-1] == "HEAD":
            return "deadbeef"
        return "origin/main"

    init_run(
        "",
        config_path=str(repo_root / ".adversarial-review.yaml"),
        repo_root=str(repo_root),
        run_shell=run_shell,
        now=lambda: datetime(2026, 8, 12, 0, 0, 0),
    )

    assert (repo_root / ".adversarial-review" / "run.json").exists()
    assert ".adversarial-review/" in (repo_root / ".gitignore").read_text()
    assert not (other_cwd / ".adversarial-review").exists()


def test_max_rounds_wrong_type_in_config_falls_back_to_default(tmp_path: pathlib.Path):
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  max_rounds: 'three'\n")
    overrides = parse_overrides("")
    config = build_run_config(
        overrides, config_path=str(config_file), run_shell=lambda cmd: ""
    )
    assert config["max_rounds"] == 3


def test_post_implementation_review_string_false_falls_back_to_default(
    tmp_path: pathlib.Path,
):
    # Regression: bool("false") == True in Python; must not be silently accepted.
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  post_implementation_review: 'false'\n")
    overrides = parse_overrides("")
    config = build_run_config(
        overrides, config_path=str(config_file), run_shell=lambda cmd: ""
    )
    assert config["post_implementation_review"] is True


def test_publish_summary_invalid_value_falls_back_to_auto(tmp_path: pathlib.Path):
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  publish_summary: 'sometimes'\n")
    overrides = parse_overrides("")
    config = build_run_config(
        overrides, config_path=str(config_file), run_shell=lambda cmd: ""
    )
    assert config["publish_summary"] == "auto"


def test_reviewers_list_with_non_str_element_falls_back_to_none(tmp_path: pathlib.Path):
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  reviewers: [generalist, 5]\n")
    overrides = parse_overrides("")
    config = build_run_config(
        overrides, config_path=str(config_file), run_shell=lambda cmd: ""
    )
    assert config["reviewers"] is None


def test_invalid_reviewers_in_config_surfaces_warning(tmp_path: pathlib.Path):
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  reviewers: [generalist, 5]\n")
    overrides = parse_overrides("")
    config = build_run_config(
        overrides, config_path=str(config_file), run_shell=lambda cmd: ""
    )
    assert config["warning"] is not None
    assert "reviewers" in config["warning"]


def test_config_warning_combines_with_cli_conflict_warning(tmp_path: pathlib.Path):
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("security:\n  path_globs: 'not-a-list'\n")
    overrides = parse_overrides(
        "--post-implementation-review --no-post-implementation-review"
    )
    config = build_run_config(
        overrides, config_path=str(config_file), run_shell=lambda cmd: ""
    )
    assert config["warning"] is not None
    assert (
        "Warning: both --post-implementation-review and "
        "--no-post-implementation-review were passed; "
        "--no-post-implementation-review takes precedence." in config["warning"]
    )
    assert "security.path_globs" in config["warning"]


def test_mode_from_config_file_alone(tmp_path: pathlib.Path):
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  mode: dry-run\n")
    overrides = parse_overrides("")
    config = build_run_config(
        overrides, config_path=str(config_file), run_shell=lambda cmd: ""
    )
    assert config["mode"] == "dry-run"


def test_cli_dry_run_overrides_config_mode_apply(tmp_path: pathlib.Path):
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  mode: apply\n")
    overrides = parse_overrides("--dry-run")
    config = build_run_config(
        overrides, config_path=str(config_file), run_shell=lambda cmd: ""
    )
    assert config["mode"] == "dry-run"


def test_main_prints_clean_message_on_bad_base_ref_no_traceback() -> None:
    script = pathlib.Path(__file__).parent.parent / "init_run.py"
    result = subprocess.run(
        [sys.executable, str(script), "--base", "origin/does-not-exist"],
        cwd=str(pathlib.Path(__file__).parent.parent.parent.parent),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert result.stderr.strip() == (
        "Base ref 'origin/does-not-exist' not found locally. Run `git fetch "
        "origin` then retry, or pass `--base <ref>` to specify a different base."
    )
