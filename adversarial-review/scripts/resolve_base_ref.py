import pathlib

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore[assignment]


DEFAULT_BASE_REF = "origin/main"


def load_config(config_path: str) -> dict:
    """Load .adversarial-review.yaml; return empty dict if missing or unreadable."""
    path = pathlib.Path(config_path)
    if not path.exists():
        return {}
    if yaml is None:
        raise RuntimeError("PyYAML is required: uv add pyyaml")
    with path.open() as f:
        return yaml.safe_load(f) or {}


def resolve_base_ref(
    cli_base: str | None,
    config_path: str = ".adversarial-review.yaml",
) -> str:
    """Resolve base ref using priority: CLI flag > config file > default."""
    if cli_base:
        return cli_base
    config = load_config(config_path)
    return config.get("review", {}).get("base_ref", DEFAULT_BASE_REF)
