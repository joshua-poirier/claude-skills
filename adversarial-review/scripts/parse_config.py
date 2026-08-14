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
