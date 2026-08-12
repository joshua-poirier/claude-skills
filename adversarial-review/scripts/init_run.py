import argparse
import shlex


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
