import json
import pathlib
import subprocess
import sys

from resolve_model import DEFAULT_MODELS, load_config, resolve_models


def test_defaults_when_no_config() -> None:
    resolved, warnings = resolve_models({})
    assert resolved == DEFAULT_MODELS
    assert resolved is not DEFAULT_MODELS  # caller must not mutate the shared default
    assert warnings == []


def test_override_single_key_leaves_others_at_default() -> None:
    resolved, warnings = resolve_models({"models": {"triage": "sonnet"}})
    assert resolved["triage"] == "sonnet"
    assert resolved["estimator"] == "haiku"
    assert resolved["meta_critic"] == "opus"
    assert warnings == []


def test_invalid_model_name_falls_back_with_warning() -> None:
    resolved, warnings = resolve_models({"models": {"risk": "gpt-4"}})
    assert resolved["risk"] == "sonnet"
    assert len(warnings) == 1
    assert "models.risk" in warnings[0]


def test_non_dict_models_block_falls_back_with_warning() -> None:
    resolved, warnings = resolve_models({"models": "not-a-dict"})
    assert resolved == DEFAULT_MODELS
    assert len(warnings) == 1
    assert "`models`" in warnings[0]


def test_models_key_absent_is_not_a_warning() -> None:
    resolved, warnings = resolve_models({"other_key": 1})
    assert resolved == DEFAULT_MODELS
    assert warnings == []


def test_explicit_null_models_section_is_not_a_warning() -> None:
    """`models:` with no value parses as {"models": None} — same as unset."""
    resolved, warnings = resolve_models({"models": None})
    assert resolved == DEFAULT_MODELS
    assert warnings == []


def test_explicit_null_model_value_is_not_a_warning() -> None:
    """`models:\\n  triage:` (blank scalar) parses as {"triage": None} —
    same as the key being left out."""
    resolved, warnings = resolve_models({"models": {"triage": None}})
    assert resolved == DEFAULT_MODELS
    assert warnings == []


def test_unknown_reviewer_key_in_config_is_ignored() -> None:
    resolved, warnings = resolve_models({"models": {"totally_unknown": "opus"}})
    assert "totally_unknown" not in resolved
    assert resolved == DEFAULT_MODELS
    assert warnings == []


def test_main_prints_resolved_json_for_repo_with_no_config(
    tmp_path: pathlib.Path,
) -> None:
    """Pins the CLI entry point: `python3 resolve_model.py <repo_root>` must
    print `{"models_resolved": ..., "config_warnings": ...}` on stdout, since
    Task 2 wires SKILL.md to invoke this script directly (issue #389, mirrors
    adversarial-review's parse_config.py `__main__` convention)."""
    script = pathlib.Path(__file__).resolve().parent.parent / "resolve_model.py"
    proc = subprocess.run(
        [sys.executable, str(script), str(tmp_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload == {"models_resolved": DEFAULT_MODELS, "config_warnings": []}


def test_load_config_missing_file(tmp_path: pathlib.Path) -> None:
    assert load_config(str(tmp_path / "nope.yaml")) == {}


def test_load_config_malformed_yaml(tmp_path: pathlib.Path) -> None:
    p = tmp_path / ".adversarial-plan-review.yaml"
    p.write_text("models: [unterminated")
    assert load_config(str(p)) == {}


def test_load_config_non_dict_root(tmp_path: pathlib.Path) -> None:
    p = tmp_path / ".adversarial-plan-review.yaml"
    p.write_text("- just\n- a\n- list\n")
    assert load_config(str(p)) == {}


def test_load_config_valid(tmp_path: pathlib.Path) -> None:
    p = tmp_path / ".adversarial-plan-review.yaml"
    p.write_text("models:\n  triage: sonnet\n")
    assert load_config(str(p)) == {"models": {"triage": "sonnet"}}
