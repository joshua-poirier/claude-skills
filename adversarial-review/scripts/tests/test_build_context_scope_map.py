import fnmatch
from pathlib import Path

import pytest
from build_context import derive_scope_map, discover_architecture_docs
from build_reviewer_inputs import _scope_filter  # pyright: ignore[reportPrivateUsage]

DEFAULT = "docs/architecture/**"


def _scope(content: str, globs: list[str] | None = None) -> tuple[list[str], list[str]]:
    return derive_scope_map([{"path": "d.md", "content": content}], globs or [])


@pytest.mark.parametrize(
    "token",
    ["*", "*/*", "**/*.py", "**/auth/**", "packages/*", "packages/**", "services/*"]
    + ["pack*/foo/**", "docs/*.md"],
)
def test_rejects_generic_globs(token: str) -> None:
    assert _scope(f"`{token}`") == ([], [token])


@pytest.mark.parametrize(
    "token",
    ["docs/adr/**", "packages/config/src/substra_config/**", "./packages/config/**"],
)
def test_accepts_specific_globs(token: str) -> None:
    assert _scope(f"`{token}`") == ([token], [])


def test_directory_normalised() -> None:
    assert _scope("`packages/observability/`")[0] == ["packages/observability/**"]


def test_bracket_file_path_accepted() -> None:
    assert _scope("`app/[id]/page.tsx`")[0] == ["app/[id]/page.tsx"]


def test_url_absolute_single_segment_rejected() -> None:
    assert _scope("https://x.io/a/b.py /abs/path.py README.md docs/") == ([], [])


def test_bare_tokens_punctuation_stripped() -> None:
    content = "see (packages/foo/), and docs/adr/**."
    assert _scope(content)[0] == ["packages/foo/**", "docs/adr/**"]


def test_config_globs_pass_through() -> None:
    assert _scope("", ["*"]) == (["*"], [])


def test_first_seen_order_dedup() -> None:
    content = "`b/x/**` a/y/** b/x/**"
    assert _scope(content)[0] == ["b/x/**", "a/y/**"]


def test_backticked_token_counted_once() -> None:
    assert _scope("`docs/adr/**`") == (["docs/adr/**"], [])
    assert _scope("`**/*.py`") == ([], ["**/*.py"])


def test_sentence_final_parenthesised_paths() -> None:
    content = "(see packages/foo/). docs/adr/**)."
    assert _scope(content)[0] == ["packages/foo/**", "docs/adr/**"]


def test_fenced_block_does_not_pair_with_inline_span() -> None:
    content = "```text\nlib/core/**\n```\nSee `src/app/**` and a stray ` here."
    assert _scope(content) == (["src/app/**", "lib/core/**"], [])


def test_span_with_spaces_split_into_tokens() -> None:
    content = "`uv run pytest services/billing/tests/` and `python scripts/x/build.py`"
    assert _scope(content) == (
        ["services/billing/tests/**", "scripts/x/build.py"],
        [],
    )


def test_rejected_suffix_absent_when_map_nonempty() -> None:
    assert _scope("`**/*.py`", ["src/app/**"]) == (["src/app/**"], ["**/*.py"])


@pytest.mark.parametrize(
    "text",
    [
        "[src/api/](docs/x.md)",
        "**src/api/**",
        "__src/api/__",
        '"src/api/"',
        "'src/api/'",
        "src/api/?",
        "src/api/!",
        "<src/api/>",
        "\u201csrc/api/\u201d",
        "\u2018src/api/\u2019",
    ],
)
def test_wrapped_bare_tokens_match_real_file(text: str) -> None:
    scope, rejected = _scope(f"see {text} now")
    assert scope == ["src/api/**"] and rejected == []
    assert any(fnmatch.fnmatch("src/api/x.py", p) for p in scope)


def test_bare_bold_leading_glob_still_rejected() -> None:
    assert _scope("**/auth/**") == ([], ["**/auth/**"])


@pytest.mark.parametrize("text", ["__init__.py", "__tests__/foo.py", "`src/v?`"])
def test_dunder_and_wildcard_question_mark_unchanged(text: str) -> None:
    scope = _scope(text)[0]
    assert scope == [text.strip("`")] or scope == []
    assert not any(p.startswith("tests") for p in scope)


@pytest.mark.parametrize(
    "text",
    [
        "prose",
        "[docs](https://x.io/a/b.py)",
        "[x](https://en.wikipedia.org/wiki/Foo_(bar))",
        "<>",
        "[](x)",
    ],
)
def test_non_path_tokens_ignored(text: str) -> None:
    assert _scope(text) == ([], [])


def test_scope_filter_matches_dot_slash_and_brackets() -> None:
    docs = "`./packages/config/**` and `app/[id]/page.tsx`"
    scope = _scope(docs)[0]
    files = [{"path": "packages/config/a.py"}, {"path": "app/[id]/page.tsx"}]
    assert _scope_filter(files, list(scope)) == files


def test_scope_filter_literal_form_is_additive_only() -> None:
    files = [{"path": "src/a.py"}, {"path": "src/c.py"}]
    assert _scope_filter(files, ["src/[ab].py"]) == files[:1]
    assert _scope_filter(files, ["./**", "./"]) == []


def _write(root: Path, rel: str, text: str = "x") -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_discover_docs_sorted_and_unreadable_logged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path, "docs/architecture/b.md")
    _write(tmp_path, "docs/architecture/a.md")
    bad = _write(tmp_path, "docs/architecture/z.md")
    (tmp_path / "docs/architecture/c.md").mkdir()
    real = Path.read_text

    def read_text(self: Path, *args: str, **kwargs: str) -> str:
        if self == bad:
            raise OSError("denied")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    docs, log = discover_architecture_docs(str(tmp_path), [DEFAULT])
    assert [d["path"] for d in docs] == [
        "docs/architecture/a.md",
        "docs/architecture/b.md",
    ]
    assert len(log) == 1 and "skipped unreadable" in log[0]


def test_discover_default_pattern_finds_nested_file(tmp_path: Path) -> None:
    _write(tmp_path, "docs/architecture/sub/x.md")
    docs, log = discover_architecture_docs(str(tmp_path), [DEFAULT])
    assert [d["path"] for d in docs] == ["docs/architecture/sub/x.md"]
    assert log == []


def test_discover_rejects_escaping_patterns(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    outside = _write(tmp_path, "secret.md", "secret")
    _write(repo, "docs/architecture/ok.md")
    (repo / "docs/architecture/link.md").symlink_to(outside)
    (repo / "docs/architecture/bad.md").write_bytes(b"\xff\xfe")
    docs, log = discover_architecture_docs(
        str(repo), ["../outside/*.md", str(outside), DEFAULT]
    )
    assert [d["path"] for d in docs] == ["docs/architecture/ok.md"]
    assert sum("outside repo" in ln for ln in log) == 3
    assert sum("skipped unreadable" in ln for ln in log) == 1


def test_discover_logs_invalid_glob_pattern(tmp_path: Path) -> None:
    docs, log = discover_architecture_docs(str(tmp_path), [""])
    assert docs == []
    assert sum("skipped architecture doc pattern" in ln for ln in log) == 1
