import pathlib

from resolve_base_ref import load_config, resolve_base_ref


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
