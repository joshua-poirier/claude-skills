"""Directory-token glob normalization for the architecture scope map (issue #129).

`build_context.derive_scope_map` turns directory paths ending in `/` found in
architecture docs into `architecture_scope_map` entries. `review-loop-controller`
filters the diff with `fnmatch.fnmatch(file_path, pattern)`, a literal matcher,
so a bare `packages/observability/` token would never match
`packages/observability/src/foo.py`. `derive_scope_map` appends `**` to such
tokens; this suite runs the real function and the real `fnmatch`.
"""

from __future__ import annotations

import fnmatch
import importlib
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "adversarial-review" / "scripts"))

build_context = importlib.import_module("build_context")


def _derive(
    docs: list[dict[str, str]], path_globs: list[str]
) -> tuple[list[str], list[str]]:
    return build_context.derive_scope_map(docs, path_globs)


def _scope(content: str, path_globs: list[str] | None = None) -> list[str]:
    docs = [{"path": "a.md", "content": content}]
    return _derive(docs, path_globs or [])[0]


def test_bare_directory_token_matches_nested_file() -> None:
    scope = _scope("`packages/observability/`")
    assert "packages/observability/**" in scope
    assert fnmatch.fnmatch(
        "packages/observability/src/foo.py", "packages/observability/**"
    )
    assert not fnmatch.fnmatch(
        "packages/observability/src/foo.py", "packages/observability/"
    )


def test_substra_542_repro() -> None:
    scope = _scope("`packages/observability/`")
    changed_files = [
        "packages/observability/src/substra_observability/_init.py",
        "packages/observability/tests/test_init.py",
    ]
    for path in changed_files:
        assert any(fnmatch.fnmatch(path, token) for token in scope), path


def test_glob_tokens_unchanged_or_rejected_when_shallow() -> None:
    assert _scope("`packages/observability/**`") == ["packages/observability/**"]
    docs = [{"path": "a.md", "content": "`src/**/*.py` `**/*.tf`"}]
    scope, rejected = _derive(docs, [])
    assert scope == []
    assert sorted(rejected) == ["**/*.tf", "src/**/*.py"]


def test_config_globs_pass_through_unchanged() -> None:
    globs = ["src/**/*.py", "**/*.tf", "packages/observability/"]
    assert _scope("", globs) == globs


def test_file_path_tokens_unchanged() -> None:
    for token in ("src/main.py", "packages/observability/src/init.py"):
        assert _scope(f"`{token}`") == [token]
