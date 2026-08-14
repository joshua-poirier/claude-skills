import pathlib
from typing import Any, cast

import yaml

DEFAULT_BASE_REF = "origin/main"


def load_config(config_path: str) -> dict[str, Any]:
    """Load .adversarial-review.yaml; return {} if missing or malformed."""
    path = pathlib.Path(config_path)
    if not path.exists():
        return {}
    with path.open() as f:
        try:
            raw: Any = yaml.safe_load(f)
        except yaml.YAMLError:
            return {}
    if not isinstance(raw, dict):
        return {}
    return dict[str, Any](raw)


def _review_section(config: dict[str, Any]) -> dict[str, Any]:
    review = config.get("review", {})
    return cast(dict[str, Any], review) if isinstance(review, dict) else {}


def _base_ref_from_review(review: dict[str, Any]) -> str:
    result = review.get("base_ref", DEFAULT_BASE_REF)
    return result if isinstance(result, str) and result else DEFAULT_BASE_REF


def resolve_base_ref(
    cli_base: str | None,
    config_path: str = ".adversarial-review.yaml",
) -> str:
    """Resolve base ref using priority: CLI flag > config file > default."""
    if cli_base:
        return cli_base
    config = load_config(config_path)
    return _base_ref_from_review(_review_section(config))


DEFAULT_MAX_ROUNDS = 5
DEFAULT_MIN_SEVERITY = "medium"
DEFAULT_MODE = "apply"
DEFAULT_FORCE_ROUND_MIN_NEW_LINES = 50
DEFAULT_POST_IMPLEMENTATION_REVIEW = True
DEFAULT_PUBLISH_SUMMARY = "auto"

_VALID_SEVERITIES = {"critical", "high", "medium", "low", "info"}
_VALID_MODES = {"apply", "dry-run"}
_VALID_PUBLISH_SUMMARY = {"auto", "always", "never"}


def _is_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def resolve_max_rounds(config: dict[str, Any]) -> int:
    value = _review_section(config).get("max_rounds", DEFAULT_MAX_ROUNDS)
    return value if _is_positive_int(value) else DEFAULT_MAX_ROUNDS


def resolve_min_severity(config: dict[str, Any]) -> str:
    value = _review_section(config).get("min_severity", DEFAULT_MIN_SEVERITY)
    if isinstance(value, str) and value in _VALID_SEVERITIES:
        return value
    return DEFAULT_MIN_SEVERITY


def resolve_mode(config: dict[str, Any]) -> str:
    """Config-level `review.mode` (apply | dry-run). `init_run.py`'s
    `build_run_config` still lets `--dry-run` override this per-run — this
    resolver only supplies the project-wide default when no CLI flag is passed."""
    value = _review_section(config).get("mode", DEFAULT_MODE)
    return value if isinstance(value, str) and value in _VALID_MODES else DEFAULT_MODE


def resolve_force_round_min_new_lines(config: dict[str, Any]) -> tuple[int, str | None]:
    review = _review_section(config)
    if "force_round_min_new_lines" not in review:
        return DEFAULT_FORCE_ROUND_MIN_NEW_LINES, None
    value = review["force_round_min_new_lines"]
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value, None
    return DEFAULT_FORCE_ROUND_MIN_NEW_LINES, (
        "Warning: force_round_min_new_lines must be a non-negative integer; "
        "defaulting to 50."
    )


def resolve_reviewers(config: dict[str, Any]) -> list[str] | None:
    value = _review_section(config).get("reviewers")
    if isinstance(value, list) and all(
        isinstance(v, str) for v in cast(list[Any], value)
    ):
        return cast(list[str], value)
    return None


def resolve_post_implementation_review(config: dict[str, Any]) -> bool:
    value = _review_section(config).get(
        "post_implementation_review", DEFAULT_POST_IMPLEMENTATION_REVIEW
    )
    return value if isinstance(value, bool) else DEFAULT_POST_IMPLEMENTATION_REVIEW


def resolve_publish_summary(config: dict[str, Any]) -> str:
    value = _review_section(config).get("publish_summary", DEFAULT_PUBLISH_SUMMARY)
    if isinstance(value, str) and value in _VALID_PUBLISH_SUMMARY:
        return value
    return DEFAULT_PUBLISH_SUMMARY


DEFAULT_ARCHITECTURE_DOCS = [
    "docs/architecture/**",
    "docs/adr/**",
    "docs/solutions-evaluation/**",
]
DEFAULT_ARCHITECTURE_PATH_GLOBS: list[str] = []
DEFAULT_SECURITY_PATH_GLOBS = [
    "**/auth/**",
    "**/authn/**",
    "**/authz/**",
    "**/crypto/**",
    "**/secrets/**",
]
DEFAULT_MAX_CHANGED_FILES = 100
DEFAULT_MAX_DIFF_LINES = 3000
DEFAULT_MODELS: dict[str, Any] = {
    "generalist": {"round_1": "haiku", "default": "sonnet"},
    "security": "sonnet",
    "architecture": "sonnet",
    "iac": "sonnet",
    "iac_ci": "sonnet",
    "meta_critic": "sonnet",
}
_VALID_MODEL_NAMES = {"haiku", "sonnet", "opus"}
_FLAT_MODEL_KEYS = ("security", "architecture", "iac", "iac_ci", "meta_critic")


def _is_str_list(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(v, str) for v in cast(list[Any], value)
    )


def resolve_architecture(config: dict[str, Any]) -> dict[str, list[str]]:
    arch_raw = config.get("architecture", {})
    arch = cast(dict[str, Any], arch_raw) if isinstance(arch_raw, dict) else {}
    docs = arch.get("docs", DEFAULT_ARCHITECTURE_DOCS)
    path_globs = arch.get("path_globs", DEFAULT_ARCHITECTURE_PATH_GLOBS)
    return {
        "docs": docs if _is_str_list(docs) else DEFAULT_ARCHITECTURE_DOCS,
        "path_globs": path_globs
        if _is_str_list(path_globs)
        else DEFAULT_ARCHITECTURE_PATH_GLOBS,
    }


def resolve_security_path_globs(config: dict[str, Any]) -> list[str]:
    security_raw = config.get("security", {})
    security = (
        cast(dict[str, Any], security_raw) if isinstance(security_raw, dict) else {}
    )
    value = security.get("path_globs", DEFAULT_SECURITY_PATH_GLOBS)
    return value if _is_str_list(value) else DEFAULT_SECURITY_PATH_GLOBS


def resolve_limits(config: dict[str, Any]) -> dict[str, int]:
    limits_raw = config.get("limits", {})
    limits = cast(dict[str, Any], limits_raw) if isinstance(limits_raw, dict) else {}
    max_changed_files = limits.get("max_changed_files", DEFAULT_MAX_CHANGED_FILES)
    max_diff_lines = limits.get("max_diff_lines", DEFAULT_MAX_DIFF_LINES)
    return {
        "max_changed_files": max_changed_files
        if _is_positive_int(max_changed_files)
        else DEFAULT_MAX_CHANGED_FILES,
        "max_diff_lines": max_diff_lines
        if _is_positive_int(max_diff_lines)
        else DEFAULT_MAX_DIFF_LINES,
    }


def resolve_models(config: dict[str, Any]) -> dict[str, Any]:
    models_raw = config.get("models", {})
    models = cast(dict[str, Any], models_raw) if isinstance(models_raw, dict) else {}

    generalist_default = cast(dict[str, str], DEFAULT_MODELS["generalist"])
    generalist_raw = models.get("generalist", {})
    generalist = (
        cast(dict[str, Any], generalist_raw) if isinstance(generalist_raw, dict) else {}
    )
    round_1 = generalist.get("round_1", generalist_default["round_1"])
    default = generalist.get("default", generalist_default["default"])

    def _valid_model(value: Any) -> bool:
        # isinstance guard first: `value in a_set` raises TypeError on an
        # unhashable value (e.g. a YAML list/dict), which must fall back to
        # the default instead of crashing the whole resolve.
        return isinstance(value, str) and value in _VALID_MODEL_NAMES

    result: dict[str, Any] = {
        "generalist": {
            "round_1": round_1
            if _valid_model(round_1)
            else generalist_default["round_1"],
            "default": default
            if _valid_model(default)
            else generalist_default["default"],
        }
    }
    for key in _FLAT_MODEL_KEYS:
        value = models.get(key, DEFAULT_MODELS[key])
        result[key] = value if _valid_model(value) else DEFAULT_MODELS[key]
    return result


def _collect_config_warnings(config: dict[str, Any]) -> list[str]:
    """Operator-facing warnings for the subset of silent-fallback keys whose
    default substitution has a concrete behavioral (not just cosmetic)
    impact: an invalid `review.reviewers` falls back to `None`, which — per
    review-loop-controller's exclusion rule — dispatches every reviewer
    instead of the operator's intended restricted subset (silently
    increasing cost); an invalid `security.path_globs` silently narrows the
    security reviewer's scope back to the built-in defaults. Other keys
    (`max_rounds`, `min_severity`, `mode`, `post_implementation_review`,
    `publish_summary`) get no warning here — an obviously-wrong fallback
    value for those is visible directly in `run.json` / reviewer behavior
    each round, so a dedicated warning is not load-bearing the way it is for
    these two silently-cost-shifting keys."""
    warnings: list[str] = []
    review = _review_section(config)
    if "reviewers" in review and resolve_reviewers(config) is None:
        warnings.append(
            "Warning: review.reviewers is invalid (must be a list of "
            "strings); falling back to None, which dispatches every "
            "reviewer instead of the configured subset."
        )
    security_raw = config.get("security", {})
    security = (
        cast(dict[str, Any], security_raw) if isinstance(security_raw, dict) else {}
    )
    if "path_globs" in security and not _is_str_list(security.get("path_globs")):
        warnings.append(
            "Warning: security.path_globs is invalid (must be a list of "
            "strings); falling back to the built-in defaults."
        )
    return warnings


def parse_config(
    repo_root: str = ".", config_path: str | None = None
) -> dict[str, Any]:
    """Load and fully resolve .adversarial-review.yaml: every documented key,
    type-validated and defaulted per-key (never as an all-or-nothing block).
    One call gets the whole surface; callers needing a single key may use the
    individual resolve_* functions directly instead.

    `config_path`, if given, is used as-is (a full file path) instead of
    being derived from `repo_root` — `init_run.py`'s `build_run_config`
    already receives a full config file path from its caller/tests, not a
    repo_root directory."""
    if config_path is None:
        config_path = str(pathlib.Path(repo_root) / ".adversarial-review.yaml")
    config = load_config(config_path)
    force_round_min_new_lines, force_round_warning = resolve_force_round_min_new_lines(
        config
    )
    return {
        "base_ref": _base_ref_from_review(_review_section(config)),
        "max_rounds": resolve_max_rounds(config),
        "min_severity": resolve_min_severity(config),
        "mode": resolve_mode(config),
        "force_round_min_new_lines": force_round_min_new_lines,
        "force_round_min_new_lines_warning": force_round_warning,
        "post_implementation_review": resolve_post_implementation_review(config),
        "reviewers": resolve_reviewers(config),
        "publish_summary": resolve_publish_summary(config),
        "architecture": resolve_architecture(config),
        "security_path_globs": resolve_security_path_globs(config),
        "limits": resolve_limits(config),
        "models": resolve_models(config),
        "config_warnings": _collect_config_warnings(config),
    }


def resolve_model(models: dict[str, Any], reviewer: str, round_num: int) -> str:
    """Pure lookup over an already-resolved models dict (see resolve_models).
    Unknown reviewer keys fall back to "sonnet" rather than raising KeyError —
    `resolve_reviewers` only validates that `review.reviewers` is a list[str],
    not that each entry names a known reviewer, so a typo'd or custom
    reviewer name must not crash dispatch."""
    if reviewer == "generalist":
        key = "round_1" if round_num == 1 else "default"
        return cast(str, models["generalist"][key])
    return cast(str, models.get(reviewer, "sonnet"))
