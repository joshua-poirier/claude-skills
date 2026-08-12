import pathlib

import pytest
from init_run import InitRunError, build_run_config, parse_overrides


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
    assert config["max_rounds"] == 5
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
