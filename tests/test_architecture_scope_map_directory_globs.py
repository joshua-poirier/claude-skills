"""Directory-token glob normalization for the architecture scope map (issue #129).

`context-builder` Step 7 extracts directory paths ending in `/` from architecture
docs into `architecture_scope_map`. `review-loop-controller` then filters the diff
with `fnmatch.fnmatch(file_path, pattern)`, which is a literal matcher, not a
directory-prefix matcher — so a bare token like `packages/observability/` never
matched `packages/observability/src/foo.py`. The controller does not skip the
architecture reviewer in this case — it falls back to passing the full unfiltered
diff with `architecture.scope_genuinely_matched = False`, a lower-confidence
best-effort path that only degrades the round's terminal status if the reviewer
ends up blocked (see `review-loop-controller/SKILL.md`'s "Architecture diff
filtering" and `references/iteration-policy.md`). This fix flips that flag to
`True` and gives the reviewer a properly scoped diff instead of the full-diff
fallback, on PRs whose architecture doc named the touched package with a bare
directory reference instead of a `**` glob.

The fix lives entirely in `context-builder/SKILL.md` prose (no Python implements
scope-map derivation or the `fnmatch` filter — confirmed via
`grep -rn fnmatch adversarial-review/`, all hits are in `.md` files). This suite
therefore does two things, mirroring tests/test_css_content_scan_gap.py:

1. Pins the new normalization instruction against edits (content guard).
2. Proves the documented rule is actually `fnmatch`-correct by reproducing it
   standalone and running it through the real stdlib `fnmatch.fnmatch`, since
   there is no importable function to call directly.
"""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTEXT_BUILDER = (
    REPO_ROOT / "adversarial-review" / "skills" / "context-builder" / "SKILL.md"
)


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def _extract_step7(text: str) -> str:
    match = re.search(
        r"(?ms)^## Step 7 — Derive architecture scope map\n(.*?)\n## Step 8",
        text,
    )
    assert match, "Step 7 — Derive architecture scope map section not found"
    return match.group(1)


def normalize_token(token: str) -> str:
    """Reproduction of the documented Step 7 normalization rule."""
    if token.endswith("/") and "*" not in token:
        return token + "**"
    return token


def test_step7_documents_directory_token_normalization() -> None:
    section = _extract_step7(_read(CONTEXT_BUILDER))
    assert "Normalize" in section, (
        "Step 7 must document a normalization sub-step for directory tokens "
        "(issue #129)"
    )
    assert "packages/observability/" in section and "**" in section, (
        "Step 7's normalization rule must give a worked example turning a bare "
        "directory token into a glob (issue #129)"
    )


def test_step7_documents_config_globs_pass_through_unchanged() -> None:
    section = _extract_step7(_read(CONTEXT_BUILDER))
    assert "path_globs" in section and (
        "unchanged" in section.lower() or "as-is" in section.lower()
    ), (
        "Step 7 must state that config-provided architecture.path_globs entries "
        "pass through unchanged (operator-authored fnmatch patterns), not just "
        "the grammar-derived directory tokens (issue #129)"
    )


def test_normalize_bare_directory_token_matches_nested_file() -> None:
    # Acceptance criterion: a doc containing `packages/observability/` produces
    # a scope map entry that matches `packages/observability/src/foo.py`.
    token = normalize_token("packages/observability/")
    assert token == "packages/observability/**"
    assert fnmatch.fnmatch("packages/observability/src/foo.py", token)
    # The pre-fix literal token must NOT match — pins the regression this fixes.
    assert not fnmatch.fnmatch(
        "packages/observability/src/foo.py", "packages/observability/"
    )


def test_normalize_reproduces_substra_542_repro() -> None:
    # Acceptance criterion: substra#542's diff would now route to the
    # architecture reviewer with ADR-0008 in context.
    token = normalize_token("packages/observability/")
    changed_files = [
        "packages/observability/src/substra_observability/_init.py",
        "packages/observability/tests/test_init.py",
    ]
    for path in changed_files:
        assert fnmatch.fnmatch(path, token), (
            f"{path} must match the normalized scope-map token (issue #129 / "
            "substra#542 repro)"
        )


def test_normalize_leaves_glob_tokens_unchanged() -> None:
    for token in ("packages/observability/**", "src/**/*.py", "**/*.tf"):
        assert normalize_token(token) == token, (
            f"tokens already containing '*' must be unchanged by "
            f"normalization: {token!r}"
        )


def test_normalize_leaves_file_path_tokens_unchanged() -> None:
    for token in ("packages/observability/README.md", "src/main.py"):
        assert normalize_token(token) == token, (
            f"file-path tokens (not ending in '/') must be unchanged: {token!r}"
        )
