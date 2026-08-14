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
