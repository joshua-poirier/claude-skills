import pathlib

from parse_config import (
    load_config,
    resolve_base_ref,
    resolve_force_round_min_new_lines,
    resolve_max_rounds,
    resolve_min_severity,
    resolve_mode,
    resolve_post_implementation_review,
    resolve_publish_summary,
    resolve_reviewers,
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
