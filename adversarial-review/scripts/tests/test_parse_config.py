import pathlib

from parse_config import (
    load_config,
    resolve_architecture,
    resolve_base_ref,
    resolve_force_round_min_new_lines,
    resolve_limits,
    resolve_max_rounds,
    resolve_min_severity,
    resolve_mode,
    resolve_model,
    resolve_models,
    resolve_post_implementation_review,
    resolve_publish_summary,
    resolve_reviewers,
    resolve_security_path_globs,
)


def test_cli_flag_wins_over_config(tmp_path: pathlib.Path) -> None:
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  base_ref: origin/develop\n")
    result = resolve_base_ref(
        cli_base="origin/feature-x",
        config_path=str(config_file),
    )
    assert result == "origin/feature-x"


def test_config_wins_over_default(tmp_path: pathlib.Path) -> None:
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  base_ref: origin/develop\n")
    result = resolve_base_ref(
        cli_base=None,
        config_path=str(config_file),
    )
    assert result == "origin/develop"


def test_default_is_origin_main(tmp_path: pathlib.Path) -> None:
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  max_rounds: 3\n")
    result = resolve_base_ref(
        cli_base=None,
        config_path=str(config_file),
    )
    assert result == "origin/main"


def test_missing_config_file_uses_default() -> None:
    result = resolve_base_ref(
        cli_base=None,
        config_path="/nonexistent/.adversarial-review.yaml",
    )
    assert result == "origin/main"


def test_load_config_returns_empty_dict_on_missing_file() -> None:
    config = load_config("/nonexistent/path.yaml")
    assert config == {}


def test_load_config_returns_parsed_yaml(tmp_path: pathlib.Path) -> None:
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  base_ref: origin/main\n  max_rounds: 5\n")
    config = load_config(str(config_file))
    assert config["review"]["base_ref"] == "origin/main"
    assert config["review"]["max_rounds"] == 5


def test_non_mapping_config_falls_back_to_default(tmp_path: pathlib.Path) -> None:
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("- one\n- two\n")
    result = resolve_base_ref(
        cli_base=None,
        config_path=str(config_file),
    )
    assert result == "origin/main"


def test_resolve_max_rounds_default_when_absent():
    assert resolve_max_rounds({}) == 5


def test_resolve_max_rounds_reads_config():
    assert resolve_max_rounds({"review": {"max_rounds": 3}}) == 3


def test_resolve_max_rounds_falls_back_on_wrong_type():
    assert resolve_max_rounds({"review": {"max_rounds": "three"}}) == 5


def test_resolve_max_rounds_falls_back_on_bool():
    # bool is a subclass of int in Python; must not be accepted as a round count
    assert resolve_max_rounds({"review": {"max_rounds": True}}) == 5


def test_resolve_min_severity_default():
    assert resolve_min_severity({}) == "medium"


def test_resolve_min_severity_reads_valid_value():
    assert resolve_min_severity({"review": {"min_severity": "high"}}) == "high"


def test_resolve_min_severity_falls_back_on_invalid_value():
    assert resolve_min_severity({"review": {"min_severity": "urgent"}}) == "medium"


def test_resolve_mode_default():
    assert resolve_mode({}) == "apply"


def test_resolve_mode_reads_valid_value():
    assert resolve_mode({"review": {"mode": "dry-run"}}) == "dry-run"


def test_resolve_mode_falls_back_on_invalid_value():
    assert resolve_mode({"review": {"mode": "yolo"}}) == "apply"


def test_resolve_force_round_min_new_lines_default_no_warning():
    value, warning = resolve_force_round_min_new_lines({})
    assert value == 50
    assert warning is None


def test_resolve_force_round_min_new_lines_reads_config():
    value, warning = resolve_force_round_min_new_lines(
        {"review": {"force_round_min_new_lines": 0}}
    )
    assert value == 0
    assert warning is None


def test_resolve_force_round_min_new_lines_warns_on_negative():
    value, warning = resolve_force_round_min_new_lines(
        {"review": {"force_round_min_new_lines": -1}}
    )
    assert value == 50
    assert warning == (
        "Warning: force_round_min_new_lines must be a non-negative integer; "
        "defaulting to 50."
    )


def test_resolve_reviewers_default_none():
    assert resolve_reviewers({}) is None


def test_resolve_reviewers_reads_list_of_str():
    assert resolve_reviewers({"review": {"reviewers": ["generalist", "security"]}}) == [
        "generalist",
        "security",
    ]


def test_resolve_reviewers_falls_back_on_non_str_element():
    assert resolve_reviewers({"review": {"reviewers": ["generalist", 5]}}) is None


def test_resolve_post_implementation_review_default_true():
    assert resolve_post_implementation_review({}) is True


def test_resolve_post_implementation_review_falls_back_on_wrong_type():
    # Regression: previously bool("false") == True silently accepted a bad string.
    assert (
        resolve_post_implementation_review(
            {"review": {"post_implementation_review": "false"}}
        )
        is True
    )


def test_resolve_publish_summary_default_auto():
    assert resolve_publish_summary({}) == "auto"


def test_resolve_publish_summary_falls_back_on_invalid_value():
    assert (
        resolve_publish_summary({"review": {"publish_summary": "sometimes"}}) == "auto"
    )


def test_resolve_architecture_defaults():
    result = resolve_architecture({})
    assert result["docs"] == [
        "docs/architecture/**",
        "docs/adr/**",
        "docs/solutions-evaluation/**",
    ]
    assert result["path_globs"] == []


def test_resolve_architecture_reads_config():
    result = resolve_architecture(
        {"architecture": {"docs": ["docs/x/**"], "path_globs": ["packages/**"]}}
    )
    assert result["docs"] == ["docs/x/**"]
    assert result["path_globs"] == ["packages/**"]


def test_resolve_architecture_falls_back_on_wrong_type():
    result = resolve_architecture({"architecture": {"docs": "not-a-list"}})
    assert result["docs"] == [
        "docs/architecture/**",
        "docs/adr/**",
        "docs/solutions-evaluation/**",
    ]


def test_resolve_security_path_globs_default():
    assert resolve_security_path_globs({}) == [
        "**/auth/**",
        "**/authn/**",
        "**/authz/**",
        "**/crypto/**",
        "**/secrets/**",
    ]


def test_resolve_security_path_globs_reads_config():
    assert resolve_security_path_globs({"security": {"path_globs": ["**/pii/**"]}}) == [
        "**/pii/**"
    ]


def test_resolve_limits_defaults():
    assert resolve_limits({}) == {"max_changed_files": 100, "max_diff_lines": 3000}


def test_resolve_limits_reads_config():
    result = resolve_limits(
        {"limits": {"max_changed_files": 50, "max_diff_lines": 1000}}
    )
    assert result == {"max_changed_files": 50, "max_diff_lines": 1000}


def test_resolve_limits_falls_back_on_invalid_value():
    result = resolve_limits({"limits": {"max_changed_files": -1}})
    assert result["max_changed_files"] == 100


def test_resolve_models_defaults():
    result = resolve_models({})
    assert result["generalist"] == {"round_1": "haiku", "default": "sonnet"}
    assert result["security"] == "sonnet"
    assert result["architecture"] == "sonnet"
    assert result["iac"] == "sonnet"
    assert result["iac_ci"] == "sonnet"
    assert result["meta_critic"] == "sonnet"


def test_resolve_models_partial_override_falls_back_per_key():
    result = resolve_models({"models": {"security": "opus"}})
    assert result["security"] == "opus"
    assert result["generalist"] == {"round_1": "haiku", "default": "sonnet"}


def test_resolve_models_generalist_partial_override():
    result = resolve_models({"models": {"generalist": {"default": "opus"}}})
    assert result["generalist"] == {"round_1": "haiku", "default": "opus"}


def test_resolve_models_falls_back_on_invalid_model_name():
    result = resolve_models({"models": {"security": "gpt4"}})
    assert result["security"] == "sonnet"


def test_resolve_models_falls_back_on_non_string_value():
    # Regression: a list/dict value must not reach the `in _VALID_MODEL_NAMES`
    # membership test unguarded — sets raise TypeError on unhashable operands.
    result = resolve_models({"models": {"security": ["opus"]}})
    assert result["security"] == "sonnet"


def test_resolve_models_falls_back_on_non_string_generalist_subkey():
    result = resolve_models({"models": {"generalist": {"default": ["opus"]}}})
    assert result["generalist"]["default"] == "sonnet"


def test_resolve_model_generalist_round_1():
    models = resolve_models({})
    assert resolve_model(models, "generalist", 1) == "haiku"


def test_resolve_model_generalist_later_round():
    models = resolve_models({})
    assert resolve_model(models, "generalist", 2) == "sonnet"


def test_resolve_model_non_generalist_ignores_round():
    models = resolve_models({})
    assert resolve_model(models, "security", 1) == "sonnet"
    assert resolve_model(models, "security", 4) == "sonnet"


def test_resolve_model_unknown_reviewer_falls_back_to_default():
    # Regression: resolve_reviewers only validates list[str], not that each
    # entry is a known reviewer key — resolve_model must not raise KeyError
    # mid-dispatch on a typo'd or custom reviewer name.
    models = resolve_models({})
    assert resolve_model(models, "my-custom-reviewer", 1) == "sonnet"


from parse_config import parse_config as parse_full_config


def test_parse_config_bundles_full_surface(tmp_path: pathlib.Path):
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text(
        "review:\n"
        "  max_rounds: 3\n"
        "models:\n"
        "  security: opus\n"
    )
    result = parse_full_config(str(tmp_path))
    assert result["base_ref"] == "origin/main"
    assert result["max_rounds"] == 3
    assert result["min_severity"] == "medium"
    assert result["mode"] == "apply"
    assert result["force_round_min_new_lines"] == 50
    assert result["force_round_min_new_lines_warning"] is None
    assert result["post_implementation_review"] is True
    assert result["reviewers"] is None
    assert result["publish_summary"] == "auto"
    assert result["architecture"]["docs"] == [
        "docs/architecture/**", "docs/adr/**", "docs/solutions-evaluation/**",
    ]
    assert result["security_path_globs"][0] == "**/auth/**"
    assert result["limits"] == {"max_changed_files": 100, "max_diff_lines": 3000}
    assert result["models"]["security"] == "opus"
    assert result["models"]["generalist"] == {"round_1": "haiku", "default": "sonnet"}
    assert result["config_warnings"] == []


def test_parse_config_missing_file_returns_all_defaults(tmp_path: pathlib.Path):
    result = parse_full_config(str(tmp_path / "nonexistent-dir"))
    assert result["max_rounds"] == 5
    assert result["limits"]["max_changed_files"] == 100


def test_parse_config_accepts_explicit_config_path(tmp_path: pathlib.Path):
    # build_run_config (Task 5) already receives a full config file path, not
    # a repo_root directory — parse_config must accept either.
    config_file = tmp_path / "custom-name.yaml"
    config_file.write_text("review:\n  max_rounds: 7\n")
    result = parse_full_config(config_path=str(config_file))
    assert result["max_rounds"] == 7


def test_parse_config_collects_reviewers_and_security_path_globs_warnings(
    tmp_path: pathlib.Path,
):
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text(
        "review:\n"
        "  reviewers: [generalist, 5]\n"
        "security:\n"
        "  path_globs: not-a-list\n"
    )
    result = parse_full_config(str(tmp_path))
    assert result["reviewers"] is None
    assert result["security_path_globs"] == [
        "**/auth/**", "**/authn/**", "**/authz/**", "**/crypto/**", "**/secrets/**",
    ]
    assert len(result["config_warnings"]) == 2
    assert any("reviewers" in w for w in result["config_warnings"])
    assert any("path_globs" in w for w in result["config_warnings"])
