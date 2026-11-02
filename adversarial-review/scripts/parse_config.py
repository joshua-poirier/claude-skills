import pathlib
from collections.abc import Callable
from typing import Any, cast

import yaml

DEFAULT_BASE_REF = "origin/main"


def load_config(config_path: str) -> dict[str, Any]:
    """Load .adversarial-review.yaml; return {} if missing or malformed.

    Fails closed on every I/O and decode error too, not just YAMLError:
    `path.exists()` is also true for a directory, a fifo, and a
    permission-denied file, and `context-builder` / `review-loop-controller`
    now call this mid-run — an unreadable config must degrade to defaults,
    not abort a review round in flight."""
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


def _section(config: dict[str, Any], name: str) -> dict[str, Any]:
    """The named top-level block, or {} if absent or not a mapping."""
    value = config.get(name, {})
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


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
    return _base_ref_from_review(_section(config, "review"))


DEFAULT_MAX_ROUNDS = 3
DEFAULT_MIN_SEVERITY = "medium"
DEFAULT_MODE = "apply"
DEFAULT_FORCE_ROUND_MIN_NEW_LINES = 50
DEFAULT_POST_IMPLEMENTATION_REVIEW = True
DEFAULT_RUFF_FORMAT_AUTOFIX = False
DEFAULT_PUBLISH_SUMMARY = "auto"

_VALID_SEVERITIES = {"critical", "high", "medium", "low", "info"}
_VALID_MODES = {"apply", "dry-run"}
_VALID_PUBLISH_SUMMARY = {"auto", "always", "never"}


def _is_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _is_non_negative_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def resolve_max_rounds(config: dict[str, Any]) -> int:
    """`review.max_rounds`. Accepts 0 (a cap of zero rounds) because the
    `--max-rounds` CLI path already does — see `test_max_rounds_zero_is_respected`
    in `adversarial-review/scripts/tests/test_init_run.py`. Rejecting it here only
    in the config path would make the same value mean two different things
    depending on where it was set."""
    value = _section(config, "review").get("max_rounds", DEFAULT_MAX_ROUNDS)
    return value if _is_non_negative_int(value) else DEFAULT_MAX_ROUNDS


def resolve_min_severity(config: dict[str, Any]) -> str:
    value = _section(config, "review").get("min_severity", DEFAULT_MIN_SEVERITY)
    if isinstance(value, str) and value in _VALID_SEVERITIES:
        return value
    return DEFAULT_MIN_SEVERITY


def resolve_mode(config: dict[str, Any]) -> str:
    """Config-level `review.mode` (apply | dry-run). `init_run.py`'s
    `build_run_config` still lets `--dry-run` override this per-run — this
    resolver only supplies the project-wide default when no CLI flag is passed."""
    value = _section(config, "review").get("mode", DEFAULT_MODE)
    return value if isinstance(value, str) and value in _VALID_MODES else DEFAULT_MODE


def resolve_force_round_min_new_lines(config: dict[str, Any]) -> tuple[int, str | None]:
    review = _section(config, "review")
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
    value = _section(config, "review").get("reviewers")
    return cast(list[str], value) if _is_str_list(value) else None


def resolve_post_implementation_review(config: dict[str, Any]) -> bool:
    value = _section(config, "review").get(
        "post_implementation_review", DEFAULT_POST_IMPLEMENTATION_REVIEW
    )
    return value if isinstance(value, bool) else DEFAULT_POST_IMPLEMENTATION_REVIEW


def resolve_ruff_format_autofix(config: dict[str, Any]) -> bool:
    value = _section(config, "review").get(
        "ruff_format_autofix", DEFAULT_RUFF_FORMAT_AUTOFIX
    )
    return value if isinstance(value, bool) else DEFAULT_RUFF_FORMAT_AUTOFIX


def resolve_publish_summary(config: dict[str, Any]) -> str:
    value = _section(config, "review").get("publish_summary", DEFAULT_PUBLISH_SUMMARY)
    if isinstance(value, str) and value in _VALID_PUBLISH_SUMMARY:
        return value
    return DEFAULT_PUBLISH_SUMMARY


DEFAULT_ARCHITECTURE_DOCS = [
    "docs/architecture/**",
    "docs/adr/**",
    "docs/solutions-evaluation/**",
]
DEFAULT_ARCHITECTURE_PATH_GLOBS: list[str] = []
DEFAULT_CONVENTIONS_DOCS = ["CLAUDE.md"]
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


def _is_valid_model_name(value: Any) -> bool:
    # isinstance guard first: `value in a_set` raises TypeError on an
    # unhashable value (e.g. a YAML list/dict), which must fall back to the
    # default instead of crashing the whole resolve.
    return isinstance(value, str) and value in _VALID_MODEL_NAMES


def _str_list_or_default(value: Any, default: list[str]) -> list[str]:
    """Validated str-list, else a *copy* of the module-level default — callers
    are told to union/extend the returned globs (context-builder Step 7), which
    would otherwise mutate the shared default for the rest of the process."""
    return cast(list[str], value) if _is_str_list(value) else list(default)


def resolve_architecture(config: dict[str, Any]) -> dict[str, list[str]]:
    arch = _section(config, "architecture")
    # `.get(key)` with no default on purpose: passing the module-level default
    # into `.get` would make it flow through `_str_list_or_default` as a *valid*
    # value and be returned by reference, defeating the copy.
    return {
        "docs": _str_list_or_default(arch.get("docs"), DEFAULT_ARCHITECTURE_DOCS),
        "path_globs": _str_list_or_default(
            arch.get("path_globs"), DEFAULT_ARCHITECTURE_PATH_GLOBS
        ),
    }


def resolve_security_path_globs(config: dict[str, Any]) -> list[str]:
    value = _section(config, "security").get("path_globs")
    return _str_list_or_default(value, DEFAULT_SECURITY_PATH_GLOBS)


def resolve_conventions(config: dict[str, Any]) -> dict[str, list[str]]:
    value = _section(config, "conventions").get("docs")
    return {"docs": _str_list_or_default(value, DEFAULT_CONVENTIONS_DOCS)}


def resolve_limits(config: dict[str, Any]) -> dict[str, int]:
    limits = _section(config, "limits")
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
    models = _section(config, "models")

    generalist_default = cast(dict[str, str], DEFAULT_MODELS["generalist"])
    generalist = _section(models, "generalist")
    round_1 = generalist.get("round_1", generalist_default["round_1"])
    default = generalist.get("default", generalist_default["default"])

    result: dict[str, Any] = {
        "generalist": {
            "round_1": round_1
            if _is_valid_model_name(round_1)
            else generalist_default["round_1"],
            "default": default
            if _is_valid_model_name(default)
            else generalist_default["default"],
        }
    }
    for key in _FLAT_MODEL_KEYS:
        value = models.get(key, DEFAULT_MODELS[key])
        result[key] = value if _is_valid_model_name(value) else DEFAULT_MODELS[key]
    return result


# (section, key, validator, consequence) for every key whose silent fallback
# has a concrete behavioral — not merely cosmetic — impact and is NOT already
# visible to the operator in `run.json`. Invalid `models.*` *values* are warned
# separately in `_collect_config_warnings` (they share one message shape), as
# are whole sections that are not mappings at all.
#
# Excluded on purpose: `review.max_rounds`, `mode`, `post_implementation_review`,
# `publish_summary` and `base_ref` are all stamped into `run.json` (see
# `init_run.py`'s `run_json` dict — that list is the authority for this
# exclusion, so check it before adding a key here), which makes a wrong
# fallback directly inspectable each round and a dedicated warning redundant.
# Everything below is not stamped anywhere, so a silent fallback is
# unobservable. `min_severity` looks like it belongs in the exclusion list but
# does NOT: it is resolved per-run and never written to `run.json`.
_WARNED_KEYS: tuple[tuple[str, str, Callable[[Any], bool], str], ...] = (
    (
        "review",
        "min_severity",
        lambda v: isinstance(v, str) and v in _VALID_SEVERITIES,
        "must be one of critical, high, medium, low, info (lowercase); falling "
        "back to medium, which silently changes the convergence floor deciding "
        "which issues block the loop",
    ),
    (
        "review",
        "reviewers",
        _is_str_list,
        "must be a list of strings; falling back to None, which dispatches "
        "every reviewer instead of the configured subset",
    ),
    (
        "security",
        "path_globs",
        _is_str_list,
        "must be a list of strings; falling back to the built-in defaults, "
        "which silently narrows the security reviewer's scope",
    ),
    (
        "architecture",
        "docs",
        _is_str_list,
        "must be a list of strings; falling back to the built-in defaults, "
        "which in a repo whose docs live elsewhere yields an empty scope map "
        "and skips the architecture reviewer entirely (FM-4)",
    ),
    (
        "architecture",
        "path_globs",
        _is_str_list,
        "must be a list of strings; falling back to [], which silently "
        "narrows the architecture reviewer's scope map",
    ),
    (
        "limits",
        "max_changed_files",
        _is_positive_int,
        "must be a positive integer; falling back to 100, which silently "
        "changes the FM-3 diff-too-large abort threshold",
    ),
    (
        "limits",
        "max_diff_lines",
        _is_positive_int,
        "must be a positive integer; falling back to 3000, which silently "
        "changes the FM-3 diff-too-large abort threshold",
    ),
    (
        "models",
        "generalist",
        lambda v: isinstance(v, dict),
        "must be a mapping with `round_1`/`default` sub-keys (unlike the "
        "other model keys, which take a flat model name); the whole "
        "generalist override is discarded",
    ),
    (
        "review",
        "ruff_format_autofix",
        lambda v: isinstance(v, bool),
        "must be true or false; falling back to false, which silently keeps "
        "ruff-format violations report-only instead of auto-fixing them",
    ),
    (
        "conventions",
        "docs",
        _is_str_list,
        'must be a list of strings; falling back to ["CLAUDE.md"], which '
        "silently drops any configured convention docs from the reviewers' "
        "context",
    ),
)


def config_file_error(config_path: str) -> str | None:
    """Warning text when the config file exists but yields no usable mapping.

    `load_config` deliberately returns `{}` for "absent", "unparseable", and
    "not a mapping" alike, so on its own the loudest possible mistake — one bad
    indent making the whole file unparseable — reverts every setting with less
    signal than a narrow typo like `limits: nope` produces. A file that parses
    to `None` (empty, or comments only) is not an error: that is a valid way to
    say "all defaults"."""
    path = pathlib.Path(config_path)
    if not path.exists():
        return None
    # Split by cause rather than reporting the exception class: "is not valid
    # YAML" and "could not be read" are the two things an operator can act on,
    # whereas ScannerError vs ParserError is noise (and unstable across PyYAML
    # versions, which would make the message untestable).
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return (
            f"Warning: {path.name} could not be read; every setting falls "
            "back to its built-in default."
        )
    try:
        raw: Any = yaml.safe_load(text)
    except yaml.YAMLError:
        return (
            f"Warning: {path.name} is not valid YAML; every setting falls "
            "back to its built-in default."
        )
    if raw is not None and not isinstance(raw, dict):
        return (
            f"Warning: {path.name} must have a mapping at its top level; "
            "every setting falls back to its built-in default."
        )
    return None


def _collect_config_warnings(
    config: dict[str, Any], file_error: str | None = None
) -> list[str]:
    """Operator-facing warnings for present-but-invalid values whose default
    substitution silently changes review behavior with no other signal. See
    `_WARNED_KEYS` for the covered set and the rationale for the exclusions.

    A key set to an explicit YAML null (`reviewers:` with no value) is treated
    as *not set* — that is a documented way to request the default — so it
    resolves to the default without a warning."""
    warnings: list[str] = []
    if file_error is not None:
        warnings.append(file_error)

    # A whole section that is not a mapping (`limits: nope`, `security: [a]`)
    # is the most likely YAML shape typo, and `_section()` swallows it into {},
    # so none of the per-key checks below would ever see it.
    for section_name in dict.fromkeys(name for name, *_ in _WARNED_KEYS):
        raw = config.get(section_name)
        if raw is not None and not isinstance(raw, dict):
            warnings.append(
                f"Warning: `{section_name}` must be a mapping; the whole block "
                "is ignored and every key under it falls back to its built-in "
                "default."
            )

    for section_name, key, is_valid, consequence in _WARNED_KEYS:
        section = _section(config, section_name)
        value = section.get(key)
        if key in section and value is not None and not is_valid(value):
            warnings.append(
                f"Warning: {section_name}.{key} is invalid ({consequence})."
            )

    # Model *values*: an unrecognised name silently changes which model reviews
    # the code, and `models` is not stamped in run.json either.
    models = _section(config, "models")
    generalist = _section(models, "generalist")
    model_values = [(f"models.{key}", models.get(key)) for key in _FLAT_MODEL_KEYS]
    model_values += [
        ("models.generalist.round_1", generalist.get("round_1")),
        ("models.generalist.default", generalist.get("default")),
    ]
    valid_names = ", ".join(sorted(_VALID_MODEL_NAMES))
    for path, value in model_values:
        if value is not None and not _is_valid_model_name(value):
            warnings.append(
                f"Warning: {path} is invalid (must be one of {valid_names}; "
                "falling back to the built-in default, which silently changes "
                "which model reviews the code)."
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
    warnings = _collect_config_warnings(config, config_file_error(config_path))
    if force_round_warning is not None:
        # One warning channel, not two: this used to ride in its own
        # `force_round_min_new_lines_warning` field, which `init_run.py` never
        # folded into the entry-point `warning`, so only the controller ever
        # printed it.
        warnings.append(force_round_warning)
    return {
        "base_ref": _base_ref_from_review(_section(config, "review")),
        "max_rounds": resolve_max_rounds(config),
        "min_severity": resolve_min_severity(config),
        "mode": resolve_mode(config),
        "force_round_min_new_lines": force_round_min_new_lines,
        "post_implementation_review": resolve_post_implementation_review(config),
        "ruff_format_autofix": resolve_ruff_format_autofix(config),
        "reviewers": resolve_reviewers(config),
        "publish_summary": resolve_publish_summary(config),
        "architecture": resolve_architecture(config),
        "security_path_globs": resolve_security_path_globs(config),
        "conventions": resolve_conventions(config),
        "limits": resolve_limits(config),
        "models": resolve_models(config),
        "config_warnings": warnings,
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


if __name__ == "__main__":
    # `python3 parse_config.py <repo_root>` -> the full resolved config as JSON
    # on stdout. The SKILL.md consumers (context-builder Step 1,
    # review-loop-controller Step 2) are LLM instructions, so they need one
    # copyable command rather than an invocation they must assemble themselves.
    import json
    import sys

    print(json.dumps(parse_config(sys.argv[1] if len(sys.argv) > 1 else ".")))
