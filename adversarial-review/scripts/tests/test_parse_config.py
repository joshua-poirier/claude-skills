import json
import pathlib
import subprocess
import sys

from parse_config import (
    load_config,
    resolve_architecture,
    resolve_base_ref,
    resolve_conventions,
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
    resolve_ruff_format_autofix,
    resolve_security_path_globs,
)
from parse_config import parse_config as parse_full_config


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


def test_load_config_returns_empty_dict_on_yaml_syntax_error(
    tmp_path: pathlib.Path,
) -> None:
    # adversarial-review/SKILL.md promises a syntactically malformed config does
    # NOT raise — it silently falls back to built-in defaults.
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  reviewers: [unclosed\n")
    assert load_config(str(config_file)) == {}


def test_load_config_returns_empty_dict_on_empty_file(tmp_path: pathlib.Path) -> None:
    # yaml.safe_load("") is None, not a dict.
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("")
    assert load_config(str(config_file)) == {}


def test_load_config_returns_empty_dict_on_unreadable_path(
    tmp_path: pathlib.Path,
) -> None:
    # path.exists() is true for a directory; .open()/.read() raises OSError.
    # context-builder and review-loop-controller call this mid-run, so it must
    # degrade to defaults instead of aborting the round.
    unreadable = tmp_path / ".adversarial-review.yaml"
    unreadable.mkdir()
    assert load_config(str(unreadable)) == {}


def test_resolve_max_rounds_default_when_absent():
    assert resolve_max_rounds({}) == 3


def test_resolve_max_rounds_reads_config():
    assert resolve_max_rounds({"review": {"max_rounds": 4}}) == 4


def test_resolve_max_rounds_falls_back_on_wrong_type():
    assert resolve_max_rounds({"review": {"max_rounds": "three"}}) == 3


def test_resolve_max_rounds_falls_back_on_bool():
    # bool is a subclass of int in Python; must not be accepted as a round count
    assert resolve_max_rounds({"review": {"max_rounds": True}}) == 3


def test_resolve_max_rounds_accepts_zero():
    # The --max-rounds CLI path honours 0 (test_init_run.py's
    # test_max_rounds_zero_is_respected); the config path must agree, or the
    # same value silently means two different things.
    assert resolve_max_rounds({"review": {"max_rounds": 0}}) == 0


def test_resolve_max_rounds_falls_back_on_negative():
    assert resolve_max_rounds({"review": {"max_rounds": -1}}) == 3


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


def test_resolve_ruff_format_autofix_default_false():
    assert resolve_ruff_format_autofix({}) is False


def test_resolve_ruff_format_autofix_reads_true():
    assert (
        resolve_ruff_format_autofix({"review": {"ruff_format_autofix": True}}) is True
    )


def test_resolve_ruff_format_autofix_falls_back_on_wrong_type():
    # Regression: bool("false") == True must not silently enable autofix.
    assert (
        resolve_ruff_format_autofix({"review": {"ruff_format_autofix": "false"}})
        is False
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


def test_resolve_architecture_falls_back_on_wrong_type_path_globs():
    result = resolve_architecture({"architecture": {"path_globs": "packages/**"}})
    assert result["path_globs"] == []


def test_resolve_architecture_does_not_return_the_shared_default_objects():
    # context-builder Step 7 unions tokens into architecture.path_globs; if the
    # resolver handed back the module global, an in-process .extend() would
    # poison every later parse_config() call in the same process.
    first = resolve_architecture({})
    first["path_globs"].append("mutated/**")
    first["docs"].append("mutated/**")
    assert resolve_architecture({})["path_globs"] == []
    assert "mutated/**" not in resolve_architecture({})["docs"]


def test_resolve_security_path_globs_does_not_return_the_shared_default_object():
    resolve_security_path_globs({}).append("mutated/**")
    assert "mutated/**" not in resolve_security_path_globs({})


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


def test_resolve_limits_falls_back_on_invalid_max_diff_lines():
    # A quoted-string typo in YAML must not silently drive the FM-3 threshold.
    result = resolve_limits({"limits": {"max_diff_lines": "3000"}})
    assert result["max_diff_lines"] == 3000
    assert resolve_limits({"limits": {"max_diff_lines": 0}})["max_diff_lines"] == 3000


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


def test_parse_config_bundles_full_surface(tmp_path: pathlib.Path):
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  max_rounds: 4\nmodels:\n  security: opus\n")
    result = parse_full_config(str(tmp_path))
    assert result["base_ref"] == "origin/main"
    assert result["max_rounds"] == 4
    assert result["min_severity"] == "medium"
    assert result["mode"] == "apply"
    assert result["force_round_min_new_lines"] == 50
    assert result["post_implementation_review"] is True
    assert result["ruff_format_autofix"] is False
    assert result["reviewers"] is None
    assert result["publish_summary"] == "auto"
    assert result["architecture"]["docs"] == [
        "docs/architecture/**",
        "docs/adr/**",
        "docs/solutions-evaluation/**",
    ]
    assert result["security_path_globs"][0] == "**/auth/**"
    assert result["limits"] == {"max_changed_files": 100, "max_diff_lines": 3000}
    assert result["models"]["security"] == "opus"
    assert result["models"]["generalist"] == {"round_1": "haiku", "default": "sonnet"}
    assert result["config_warnings"] == []


def test_parse_config_missing_file_returns_all_defaults(tmp_path: pathlib.Path):
    result = parse_full_config(str(tmp_path / "nonexistent-dir"))
    assert result["max_rounds"] == 3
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
        "review:\n  reviewers: [generalist, 5]\nsecurity:\n  path_globs: not-a-list\n"
    )
    result = parse_full_config(str(tmp_path))
    assert result["reviewers"] is None
    assert result["security_path_globs"] == [
        "**/auth/**",
        "**/authn/**",
        "**/authz/**",
        "**/crypto/**",
        "**/secrets/**",
    ]
    assert result["config_warnings"] == [
        "Warning: review.reviewers is invalid (must be a list of strings; "
        "falling back to None, which dispatches every reviewer instead of "
        "the configured subset).",
        "Warning: security.path_globs is invalid (must be a list of strings; "
        "falling back to the built-in defaults, which silently narrows the "
        "security reviewer's scope).",
    ]


def test_parse_config_warns_on_invalid_architecture_limits_and_models_generalist(
    tmp_path: pathlib.Path,
):
    # These keys are stamped nowhere in run.json, so a silent fallback is
    # otherwise unobservable: bad architecture globs skip the architecture
    # reviewer entirely (FM-4), bad limits move the FM-3 abort threshold, and a
    # flat `generalist` discards the whole model override.
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text(
        "architecture:\n"
        "  docs: docs/adr/**\n"
        "  path_globs: packages/**\n"
        "limits:\n"
        '  max_changed_files: "100"\n'
        "  max_diff_lines: 0\n"
        "models:\n"
        "  generalist: opus\n"
    )
    result = parse_full_config(str(tmp_path))
    warned = [
        w.split(" is invalid")[0].removeprefix("Warning: ")
        for w in result["config_warnings"]
    ]
    assert warned == [
        "architecture.docs",
        "architecture.path_globs",
        "limits.max_changed_files",
        "limits.max_diff_lines",
        "models.generalist",
    ]
    assert result["architecture"]["path_globs"] == []
    assert result["limits"] == {"max_changed_files": 100, "max_diff_lines": 3000}
    assert result["models"]["generalist"] == {"round_1": "haiku", "default": "sonnet"}


def test_parse_config_explicit_null_is_not_a_warning(tmp_path: pathlib.Path):
    # `reviewers:` with no value is a documented way to say "not set" — it must
    # resolve to the default silently, not be reported as an invalid value.
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  reviewers:\nsecurity:\n  path_globs:\n")
    result = parse_full_config(str(tmp_path))
    assert result["reviewers"] is None
    assert result["security_path_globs"][0] == "**/auth/**"
    assert result["config_warnings"] == []


def test_cli_entry_point_prints_resolved_config_as_json(tmp_path: pathlib.Path):
    # Both SKILL.md consumers now invoke this as `python3 parse_config.py
    # <repo_root>` and parse stdout, so the __main__ block is a real contract.
    script = pathlib.Path(__file__).resolve().parent.parent / "parse_config.py"
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  max_rounds: 3\nmodels:\n  security: opus\n")
    completed = subprocess.run(  # nosec B603
        [sys.executable, str(script), str(tmp_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(completed.stdout)
    assert payload["max_rounds"] == 3
    assert payload["models"]["security"] == "opus"
    assert payload["limits"] == {"max_changed_files": 100, "max_diff_lines": 3000}
    assert payload["config_warnings"] == []


def test_parse_config_warns_on_non_mapping_sections(tmp_path: pathlib.Path):
    # A list/scalar where a mapping belongs is the most likely YAML shape typo,
    # and _section() swallows it into {} — so without this sweep none of the
    # per-key checks would ever see it.
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("limits: nope\nsecurity:\n  - a\nmodels: sonnet\n")
    result = parse_full_config(str(tmp_path))
    assert result["config_warnings"] == [
        "Warning: `security` must be a mapping; the whole block is ignored and "
        "every key under it falls back to its built-in default.",
        "Warning: `limits` must be a mapping; the whole block is ignored and "
        "every key under it falls back to its built-in default.",
        "Warning: `models` must be a mapping; the whole block is ignored and "
        "every key under it falls back to its built-in default.",
    ]
    assert result["limits"] == {"max_changed_files": 100, "max_diff_lines": 3000}
    assert result["models"]["security"] == "sonnet"


def test_parse_config_warns_on_unrecognised_model_names(tmp_path: pathlib.Path):
    # An unknown model name silently changes which model reviews the code, and
    # `models` is not stamped in run.json either.
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text(
        "models:\n  security: gpt4\n  generalist:\n    default: gpt4\n"
    )
    result = parse_full_config(str(tmp_path))
    assert result["config_warnings"] == [
        "Warning: models.security is invalid (must be one of haiku, opus, "
        "sonnet; falling back to the built-in default, which silently changes "
        "which model reviews the code).",
        "Warning: models.generalist.default is invalid (must be one of haiku, "
        "opus, sonnet; falling back to the built-in default, which silently "
        "changes which model reviews the code).",
    ]
    assert result["models"]["security"] == "sonnet"
    assert result["models"]["generalist"]["default"] == "sonnet"


def test_parse_config_folds_force_round_warning_into_config_warnings(
    tmp_path: pathlib.Path,
):
    # One warning channel: this used to ride in its own field, which
    # init_run.py never folded into the entry-point `warning`.
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  force_round_min_new_lines: -1\n")
    result = parse_full_config(str(tmp_path))
    assert result["force_round_min_new_lines"] == 50
    assert "force_round_min_new_lines_warning" not in result
    assert result["config_warnings"] == [
        "Warning: force_round_min_new_lines must be a non-negative integer; "
        "defaulting to 50."
    ]


def test_parse_config_warns_on_unparseable_config_file(tmp_path: pathlib.Path):
    # load_config returns {} for absent, unparseable and non-mapping alike, so
    # without this the loudest possible mistake is the quietest one.
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  reviewers: [unclosed\n")
    result = parse_full_config(str(tmp_path))
    assert result["max_rounds"] == 3
    assert result["config_warnings"] == [
        "Warning: .adversarial-review.yaml is not valid YAML; every setting "
        "falls back to its built-in default."
    ]


def test_parse_config_warns_on_non_mapping_top_level(tmp_path: pathlib.Path):
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("- one\n- two\n")
    result = parse_full_config(str(tmp_path))
    assert result["config_warnings"] == [
        "Warning: .adversarial-review.yaml must have a mapping at its top "
        "level; every setting falls back to its built-in default."
    ]


def test_parse_config_empty_file_is_not_an_error(tmp_path: pathlib.Path):
    # An empty (or comments-only) config is a valid way to say "all defaults".
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("# all defaults\n")
    result = parse_full_config(str(tmp_path))
    assert result["config_warnings"] == []


def test_parse_config_warns_on_invalid_min_severity(tmp_path: pathlib.Path):
    # min_severity is NOT written to run.json (see init_run.py's run_json), so
    # a silent fallback here changes the convergence floor with no trace.
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  min_severity: High\n")
    result = parse_full_config(str(tmp_path))
    assert result["min_severity"] == "medium"
    assert result["config_warnings"] == [
        "Warning: review.min_severity is invalid (must be one of critical, "
        "high, medium, low, info (lowercase); falling back to medium, which "
        "silently changes the convergence floor deciding which issues block "
        "the loop)."
    ]


def test_parse_config_warns_on_invalid_ruff_format_autofix(tmp_path: pathlib.Path):
    # `maybe` (not `yes`/`no`) deliberately avoids PyYAML's YAML-1.1 boolean
    # coercion (yes/no/on/off parse as bool), so this exercises the
    # non-bool-value warning path rather than silently parsing to `True`.
    config_file = tmp_path / ".adversarial-review.yaml"
    config_file.write_text("review:\n  ruff_format_autofix: maybe\n")
    result = parse_full_config(str(tmp_path))
    assert result["ruff_format_autofix"] is False
    assert result["config_warnings"] == [
        "Warning: review.ruff_format_autofix is invalid (must be true or false; "
        "falling back to false, which silently keeps ruff-format violations "
        "report-only instead of auto-fixing them)."
    ]


def test_resolve_conventions_defaults():
    assert resolve_conventions({}) == {"docs": ["CLAUDE.md"]}


def test_resolve_conventions_reads_config():
    cfg = {"conventions": {"docs": ["CLAUDE.md", "docs/review.md"]}}
    assert resolve_conventions(cfg) == {"docs": ["CLAUDE.md", "docs/review.md"]}


def test_resolve_conventions_non_list_falls_back():
    assert resolve_conventions({"conventions": {"docs": "x.md"}})["docs"] == [
        "CLAUDE.md"
    ]


def test_resolve_conventions_keeps_empty_list():
    # `[]` is the documented opt-out; it must not fall back to ["CLAUDE.md"].
    assert resolve_conventions({"conventions": {"docs": []}}) == {"docs": []}


def test_parse_config_empty_conventions_docs_kept_without_warning(
    tmp_path: pathlib.Path,
):
    (tmp_path / ".adversarial-review.yaml").write_text("conventions:\n  docs: []\n")
    result = parse_full_config(str(tmp_path))
    assert result["conventions"] == {"docs": []}
    assert result["config_warnings"] == []


def test_parse_config_warns_on_invalid_conventions_docs(tmp_path: pathlib.Path):
    (tmp_path / ".adversarial-review.yaml").write_text(
        "conventions:\n  docs: nope.md\n"
    )
    result = parse_full_config(str(tmp_path))
    assert result["conventions"] == {"docs": ["CLAUDE.md"]}
    assert len(result["config_warnings"]) == 1
    assert "conventions.docs" in result["config_warnings"][0]


def test_parse_config_valid_conventions_docs_no_warning(tmp_path: pathlib.Path):
    (tmp_path / ".adversarial-review.yaml").write_text(
        "conventions:\n  docs: [a.md, b.md]\n"
    )
    result = parse_full_config(str(tmp_path))
    assert result["conventions"] == {"docs": ["a.md", "b.md"]}
    assert result["config_warnings"] == []
