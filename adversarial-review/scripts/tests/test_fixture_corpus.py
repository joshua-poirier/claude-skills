import json
import re
import sys
from pathlib import Path

import pytest
from normalize_diff import parse_diff

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
DOMAINS = REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"
AGENTS_DIR = REPO_ROOT / "adversarial-review" / "agents"
FIXTURE_CHECK_SKILL = (
    REPO_ROOT / "adversarial-review" / "skills" / "fixture-check" / "SKILL.md"
)

REQUIRED_META_KEYS = {
    "issue",
    "reviewer",
    "root_cause_category",
    "pattern",
    "positive",
    "negative",
}

# Shared allowlist of reviewer agent stems a fixture's meta.json may name.
# adversarial-review/skills/fixture-check/SKILL.md enforces this same allowlist
# before dispatching a fixture's reviewer — keep both lists in sync.
VALID_REVIEWERS = {
    "reviewer-generalist",
    "reviewer-security",
    "reviewer-architecture",
    "reviewer-iac",
    "reviewer-iac-ci",
}


def _fixture_dirs():
    return sorted(p for p in FIXTURES_DIR.iterdir() if p.is_dir())


def test_fixture_corpus_not_empty():
    assert len(_fixture_dirs()) >= 2, (
        "fixture corpus is empty or FIXTURES_DIR path is wrong"
    )


@pytest.mark.parametrize("fixture_dir", _fixture_dirs(), ids=lambda p: p.name)
def test_fixture_has_required_files(fixture_dir: Path):
    for name in ("positive.diff", "negative.diff", "meta.json"):
        assert (fixture_dir / name).is_file(), f"{fixture_dir.name} missing {name}"


@pytest.mark.parametrize("fixture_dir", _fixture_dirs(), ids=lambda p: p.name)
def test_fixture_meta_has_required_keys(fixture_dir: Path):
    meta = json.loads((fixture_dir / "meta.json").read_text())
    missing = REQUIRED_META_KEYS - meta.keys()
    assert not missing, f"{fixture_dir.name}/meta.json missing keys: {missing}"
    assert "expect_finding" in meta["positive"]
    assert "expect_finding" in meta["negative"]


def _resolve_reviewer_file(reviewer: str) -> Path:
    """Validate `reviewer` against the allowlist and containment boundary.

    `reviewer` is contributor-supplied fixture content (see fixtures/README.md)
    — validate it against the allowlist and confirm the resolved path cannot
    escape AGENTS_DIR before ever building a path from it, so a malicious
    fixture is caught here in CI rather than only when a maintainer later runs
    the fixture-check skill (which reads this file's raw text as a
    full-tool-access agent's prompt). Raises AssertionError on rejection so
    both the fixture-corpus test and the dedicated rejection-path tests below
    share one enforcement point.
    """
    assert reviewer in VALID_REVIEWERS, (
        f"reviewer {reviewer!r} is not in the allowlist {sorted(VALID_REVIEWERS)}"
    )
    reviewer_file = (AGENTS_DIR / f"{reviewer}.md").resolve()
    assert reviewer_file.is_relative_to(AGENTS_DIR.resolve()), (
        f"resolved reviewer path escapes {AGENTS_DIR}"
    )
    return reviewer_file


@pytest.mark.parametrize("fixture_dir", _fixture_dirs(), ids=lambda p: p.name)
def test_fixture_reviewer_exists(fixture_dir: Path):
    meta = json.loads((fixture_dir / "meta.json").read_text())
    reviewer_file = _resolve_reviewer_file(meta["reviewer"])
    assert reviewer_file.is_file(), (
        f"{fixture_dir.name}: no such reviewer {meta['reviewer']}"
    )


def test_resolve_reviewer_file_rejects_out_of_allowlist_value():
    # Exercises the rejection arm of the VALID_REVIEWERS check — this arm
    # never fires against the corpus's own fixtures, which all name valid
    # reviewers, so nothing would catch a future silent weakening of the
    # allowlist assert without a test that supplies an invalid value directly.
    with pytest.raises(AssertionError, match="not in the allowlist"):
        _resolve_reviewer_file("not-a-real-reviewer")


def test_resolve_reviewer_file_containment_check_rejects_traversal(
    monkeypatch: pytest.MonkeyPatch,
):
    # The is_relative_to containment check in _resolve_reviewer_file is
    # unreachable through the current allowlist alone: VALID_REVIEWERS is a
    # strict set of exact strings, so any traversal payload is already
    # rejected by the allowlist assert before the containment check would run.
    # The containment check exists as defense in depth for if VALID_REVIEWERS
    # is ever loosened to a prefix/regex check instead of an exact set — to
    # actually exercise the guarded code path (not a copy of its logic) rather
    # than testing the two asserts in isolation, temporarily widen the
    # allowlist to admit a traversal payload and call the real function.
    traversal_value = "../../../../etc/passwd"
    monkeypatch.setattr(
        sys.modules[__name__], "VALID_REVIEWERS", VALID_REVIEWERS | {traversal_value}
    )
    with pytest.raises(AssertionError, match="escapes"):
        _resolve_reviewer_file(traversal_value)


def test_fixture_check_skill_allowlist_matches_valid_reviewers():
    # fixture-check/SKILL.md restates VALID_REVIEWERS in prose (see the
    # comment at its definition above) because the skill is a markdown
    # instruction file, not Python, and can't import the constant. This test
    # is the automated sync check called for at that comment: it parses the
    # allowlist SKILL.md documents and fails CI if it drifts from
    # VALID_REVIEWERS, instead of relying solely on the "keep both in sync"
    # comment in each file.
    skill_text = FIXTURE_CHECK_SKILL.read_text()
    match = re.search(r"allowlist `\{([^}]+)\}`", skill_text, re.DOTALL)
    assert match, "fixture-check/SKILL.md: could not find the allowlist prose to check"
    documented = {name.strip() for name in match.group(1).replace("\n", " ").split(",")}
    assert documented == VALID_REVIEWERS, (
        f"fixture-check/SKILL.md's documented allowlist {sorted(documented)} "
        f"has drifted from VALID_REVIEWERS {sorted(VALID_REVIEWERS)}"
    )


@pytest.mark.parametrize("fixture_dir", _fixture_dirs(), ids=lambda p: p.name)
def test_fixture_category_in_controlled_vocabulary(fixture_dir: Path):
    meta = json.loads((fixture_dir / "meta.json").read_text())
    domains_text = DOMAINS.read_text()
    valid_categories = set(
        re.findall(r"^\| `([a-z0-9-]+)` \|", domains_text, re.MULTILINE)
    )
    assert meta["root_cause_category"] in valid_categories, (
        f"{fixture_dir.name}: {meta['root_cause_category']} not in reviewer-domains.md"
    )


@pytest.mark.parametrize("fixture_dir", _fixture_dirs(), ids=lambda p: p.name)
def test_fixture_diffs_parse(fixture_dir: Path):
    for name in ("positive.diff", "negative.diff"):
        diff_text = (fixture_dir / name).read_text()
        payload = parse_diff(diff_text, base_ref="origin/main", round=1)
        assert payload["files"], f"{fixture_dir.name}/{name} parsed with zero files"


@pytest.mark.parametrize("fixture_dir", _fixture_dirs(), ids=lambda p: p.name)
def test_fixture_pair_actually_differs(fixture_dir: Path):
    positive = (fixture_dir / "positive.diff").read_text()
    negative = (fixture_dir / "negative.diff").read_text()
    assert positive != negative, (
        f"{fixture_dir.name}: positive and negative diffs are identical"
    )
