import argparse
import json
import pathlib
import shlex
import shutil
import subprocess  # nosec B404
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from typing import Any, cast

from resolve_base_ref import DEFAULT_BASE_REF, load_config


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="adversarial-review", add_help=False)
    parser.add_argument("--base")
    parser.add_argument("--no-comment", action="store_true")
    parser.add_argument("--max-rounds", type=int)
    parser.add_argument("--reviewers")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--strict-head", action="store_true")
    parser.add_argument("--post-implementation-review", action="store_true")
    parser.add_argument("--no-post-implementation-review", action="store_true")
    return parser


def parse_overrides(raw_args: str) -> argparse.Namespace:
    """Parse the raw per-run override string from the slash-command invocation."""
    tokens = shlex.split(raw_args) if raw_args else []
    return _build_arg_parser().parse_args(tokens)


class InitRunError(Exception):
    """Raised for unrecoverable init-time failures (e.g. FM-1 missing base ref)."""


def _default_run_shell(cmd: list[str], cwd: str = ".") -> str:
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)  # nosec B603 B607
    if result.returncode != 0:
        raise RuntimeError(
            f"Command {cmd} failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    return result.stdout.rstrip("\n")


def build_run_config(
    overrides: argparse.Namespace,
    config_path: str = ".adversarial-review.yaml",
    run_shell: Callable[[list[str]], str] | None = None,
) -> dict[str, Any]:
    """Resolve the full run.json config from CLI overrides + config file, without
    touching the filesystem beyond reading config_path and invoking run_shell.

    Loads config_path exactly once (no separate resolve_base_ref() call, which
    would parse the same YAML a second time): base_ref is resolved inline from
    the already-loaded `review` dict."""
    if run_shell is None:
        run_shell = _default_run_shell

    config = load_config(config_path)
    review_raw = config.get("review", {})
    review: dict[str, Any] = (
        cast(dict[str, Any], review_raw) if isinstance(review_raw, dict) else {}
    )

    base_ref: str = overrides.base or review.get("base_ref") or DEFAULT_BASE_REF
    try:
        # --end-of-options prevents a base_ref starting with "-" (e.g. from a
        # malicious .adversarial-review.yaml) from being parsed as a git flag.
        run_shell(["git", "rev-parse", "--verify", "--end-of-options", base_ref])
    except RuntimeError as exc:
        raise InitRunError(
            f"Base ref '{base_ref}' not found locally. Run `git fetch origin` "
            "then retry, or pass `--base <ref>` to specify a different base."
        ) from exc

    warning = None
    if overrides.post_implementation_review and overrides.no_post_implementation_review:
        warning = (
            "Warning: both --post-implementation-review and "
            "--no-post-implementation-review were passed; "
            "--no-post-implementation-review takes precedence."
        )

    post_implementation_review: bool
    if overrides.no_post_implementation_review:
        post_implementation_review = False
    elif overrides.post_implementation_review:
        post_implementation_review = True
    else:
        post_implementation_review = bool(
            review.get("post_implementation_review", True)
        )

    reviewers: list[str] | None = None
    if overrides.reviewers:
        reviewers = [r.strip() for r in overrides.reviewers.split(",") if r.strip()]
    elif isinstance(review.get("reviewers"), list):
        reviewers = cast(list[str], review["reviewers"])

    return {
        "base_ref": base_ref,
        "mode": "dry-run" if overrides.dry_run else "apply",
        "publish_summary": "never"
        if overrides.no_comment
        else review.get("publish_summary", "auto"),
        "current_round": 1,
        "max_rounds": (
            overrides.max_rounds
            if overrides.max_rounds is not None
            else review.get("max_rounds", 5)
        ),
        "reviewers": reviewers,
        "strict_head": overrides.strict_head,
        "post_implementation_review": post_implementation_review,
        "warning": warning,
    }


def ensure_gitignored(gitignore_path: str = ".gitignore") -> None:
    path = pathlib.Path(gitignore_path)
    existing = path.read_text() if path.exists() else ""
    if ".adversarial-review/" in existing.splitlines():
        return
    with path.open("a") as f:
        if existing and not existing.endswith("\n"):
            f.write("\n")
        f.write(".adversarial-review/\n")


def init_run(
    raw_args: str,
    config_path: str | None = None,
    repo_root: str = ".",
    run_shell: Callable[[list[str]], str] | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, Any]:
    """Full run-init sequence: parse -> resolve -> verify -> wipe -> write run.json
    -> gitignore guard. Raises InitRunError on FM-1 (missing base ref).

    All filesystem paths (`.adversarial-review.yaml` default, `.adversarial-review/`,
    `.gitignore`) resolve against `repo_root`, not the process's CWD — the caller
    (SKILL.md Step 1) must invoke this with CWD already at the repo root, since
    `repo_root` defaults to `"."`."""
    root = pathlib.Path(repo_root)
    if config_path is None:
        config_path = str(root / ".adversarial-review.yaml")
    if run_shell is None:
        run_shell = partial(_default_run_shell, cwd=str(root))

    overrides = parse_overrides(raw_args)
    config = build_run_config(overrides, config_path=config_path, run_shell=run_shell)

    run_dir = root / ".adversarial-review"
    shutil.rmtree(run_dir, ignore_errors=True)
    run_dir.mkdir()

    head_sha = run_shell(["git", "rev-parse", "HEAD"])
    timestamp = now()
    run_id = timestamp.strftime("%Y%m%dT%H%M%S")

    run_json = {
        "run_id": run_id,
        "base_ref": config["base_ref"],
        "head_sha": head_sha,
        "started_at": timestamp.isoformat(),
        "mode": config["mode"],
        "publish_summary": config["publish_summary"],
        "current_round": config["current_round"],
        "max_rounds": config["max_rounds"],
        "reviewers": config["reviewers"],
        "strict_head": config["strict_head"],
        "post_implementation_review": config["post_implementation_review"],
    }
    (run_dir / "run.json").write_text(json.dumps(run_json, indent=2) + "\n")

    ensure_gitignored(str(root / ".gitignore"))

    return {**config, "run_id": run_id, "head_sha": head_sha}


if __name__ == "__main__":
    import sys

    try:
        result = init_run(shlex.join(sys.argv[1:]))
    except InitRunError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    except Exception as exc:  # print a clean message instead of a raw traceback
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result, indent=2))
