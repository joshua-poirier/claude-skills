"""Model resolution for adversarial-plan-review agent dispatch (issue #389).

Precomputed once per run by the SKILL.md controller (Step 4) and stamped
into run.json as `models_resolved`, so every agent dispatch reads its model
from the run record instead of a hardcoded per-agent frontmatter pin, and
the resolved choice becomes part of the reproducible run record.

adversarial-plan-review is a single-round process (run.json.max_rounds is
always 1 — see SKILL.md, "This is a single-round process"), unlike
adversarial-review's parse_config.resolve_model(models, reviewer, round),
which needs a round argument because its `generalist` reviewer has a real
round_1/default cost-tier split across a multi-round loop. No reviewer here
has or could reach a second round, so this module's resolve_models() per-key
resolution takes no round argument — see the implementation plan for this
ticket for the full rationale.
"""

from __future__ import annotations

import pathlib
from typing import Any, cast

import yaml

DEFAULT_MODELS: dict[str, str] = {
    "estimator": "haiku",
    "triage": "haiku",
    "completeness": "sonnet",
    "feasibility": "sonnet",
    "alternatives": "sonnet",
    "scope": "sonnet",
    "risk": "sonnet",
    "plan_reviser": "sonnet",
    "meta_critic": "opus",
}

_VALID_MODEL_NAMES = {"haiku", "sonnet", "opus"}


def load_config(config_path: str) -> dict[str, Any]:
    """Load .adversarial-plan-review.yaml; return {} if missing or malformed.

    Fails closed on every I/O and decode error, not just YAMLError, mirroring
    adversarial-review's parse_config.load_config: an unreadable or invalid
    config must degrade to defaults, not abort a review run."""
    path = pathlib.Path(config_path)
    if not path.exists():
        return {}
    try:
        with path.open(encoding="utf-8") as f:
            raw: Any = yaml.safe_load(f)
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return dict[str, Any](raw)


def _is_valid_model_name(value: Any) -> bool:
    # isinstance guard first: a YAML list/dict value is unhashable and would
    # raise TypeError from `in a_set` instead of falling back to the default.
    return isinstance(value, str) and value in _VALID_MODEL_NAMES


def resolve_models(config: dict[str, Any]) -> tuple[dict[str, str], list[str]]:
    """Fully resolved {agent_key: model} map, deep-merged with
    DEFAULT_MODELS per-key (a partially-specified `models` block never
    replaces the whole thing), plus operator-facing warnings for
    present-but-invalid values."""
    raw_models = config.get("models", {})
    models: dict[str, Any] = (
        cast(dict[str, Any], raw_models) if isinstance(raw_models, dict) else {}
    )
    warnings: list[str] = []
    # `raw_models is not None`: an explicit YAML null (`models:` with no
    # value) means "not set," same as the key being absent, and must not
    # warn — mirrors parse_config.py's `value is not None` guards.
    models_is_bad_type = raw_models is not None and not isinstance(raw_models, dict)
    if "models" in config and models_is_bad_type:
        warnings.append(
            "Warning: `models` must be a mapping; the whole block is "
            "ignored and every key falls back to its built-in default."
        )

    valid_names = ", ".join(sorted(_VALID_MODEL_NAMES))
    result: dict[str, str] = {}
    for key, default in DEFAULT_MODELS.items():
        value = models.get(key, default)
        if _is_valid_model_name(value):
            result[key] = cast(str, value)
        else:
            result[key] = default
            # Same null-is-unset rule per-key: `models:\n  triage:` (blank
            # scalar) must fall back silently, not warn.
            if key in models and value is not None:
                warnings.append(
                    f"Warning: models.{key} is invalid (must be one of "
                    f"{valid_names}; falling back to {default}, which "
                    "silently changes which model reviews the plan)."
                )
    return result, warnings


if __name__ == "__main__":
    # `python3 resolve_model.py <repo_root>` -> {"models_resolved": ...,
    # "config_warnings": ...} as JSON on stdout. Mirrors parse_config.py's
    # `__main__` convention (adversarial-review/scripts/parse_config.py) so
    # SKILL.md consumers get one copyable runnable command instead of an
    # inline `python3 -c` heredoc that splices a path into a Python string
    # literal.
    import json
    import sys

    _repo_root = sys.argv[1] if len(sys.argv) > 1 else "."
    _config_path = str(pathlib.Path(_repo_root) / ".adversarial-plan-review.yaml")
    _resolved, _warnings = resolve_models(load_config(_config_path))
    print(json.dumps({"models_resolved": _resolved, "config_warnings": _warnings}))
