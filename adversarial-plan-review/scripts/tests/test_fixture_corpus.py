import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
DOMAINS = REPO_ROOT / "adversarial-plan-review" / "references" / "reviewer-domains.md"

REQUIRED_META_KEYS = {
    "issue",
    "reviewer",
    "root_cause_category",
    "pattern",
    "positive",
    "negative",
}

# The five Phase-2 specialist reviewers are the only ones with a
# root_cause_category vocabulary in reviewer-domains.md — reviewer-triage
# findings are orientation-only and are never assigned a category, so
# fixtures naming it would have no vocabulary to validate against.
VALID_REVIEWERS = {
    "reviewer-completeness",
    "reviewer-feasibility",
    "reviewer-alternatives",
    "reviewer-scope",
    "reviewer-risk",
}


def _fixture_dirs():
    return sorted(p for p in FIXTURES_DIR.iterdir() if p.is_dir())


def test_fixture_corpus_not_empty():
    assert len(_fixture_dirs()) >= 2, (
        "fixture corpus is empty or FIXTURES_DIR path is wrong"
    )


@pytest.mark.parametrize("fixture_dir", _fixture_dirs(), ids=lambda p: p.name)
def test_fixture_has_required_files(fixture_dir: Path):
    for name in ("positive-plan.md", "negative-plan.md", "meta.json"):
        assert (fixture_dir / name).is_file(), f"{fixture_dir.name} missing {name}"


@pytest.mark.parametrize("fixture_dir", _fixture_dirs(), ids=lambda p: p.name)
def test_fixture_meta_has_required_keys(fixture_dir: Path):
    meta = json.loads((fixture_dir / "meta.json").read_text())
    missing = REQUIRED_META_KEYS - meta.keys()
    assert not missing, f"{fixture_dir.name}/meta.json missing keys: {missing}"
    assert "expect_finding" in meta["positive"]
    assert "expect_finding" in meta["negative"]


@pytest.mark.parametrize("fixture_dir", _fixture_dirs(), ids=lambda p: p.name)
def test_fixture_reviewer_in_allowlist(fixture_dir: Path):
    meta = json.loads((fixture_dir / "meta.json").read_text())
    assert meta["reviewer"] in VALID_REVIEWERS, (
        f"{fixture_dir.name}: reviewer {meta['reviewer']!r} not in allowlist "
        f"{sorted(VALID_REVIEWERS)}"
    )


@pytest.mark.parametrize("fixture_dir", _fixture_dirs(), ids=lambda p: p.name)
def test_fixture_category_in_controlled_vocabulary(fixture_dir: Path):
    meta = json.loads((fixture_dir / "meta.json").read_text())
    domains_text = DOMAINS.read_text()
    valid_categories = set(
        re.findall(r"^\| `([a-z0-9-]+)` \|", domains_text, re.MULTILINE)
    )
    assert valid_categories, (
        "no categories parsed from reviewer-domains.md — the table format "
        "likely changed and the regex above needs updating (not a fixture defect)"
    )
    assert meta["root_cause_category"] in valid_categories, (
        f"{fixture_dir.name}: {meta['root_cause_category']} not in reviewer-domains.md"
    )


@pytest.mark.parametrize("fixture_dir", _fixture_dirs(), ids=lambda p: p.name)
def test_fixture_pair_actually_differs(fixture_dir: Path):
    positive = (fixture_dir / "positive-plan.md").read_text()
    negative = (fixture_dir / "negative-plan.md").read_text()
    assert positive != negative, (
        f"{fixture_dir.name}: positive and negative plans are identical"
    )


@pytest.mark.parametrize("fixture_dir", _fixture_dirs(), ids=lambda p: p.name)
def test_fixture_plans_nonempty(fixture_dir: Path):
    for name in ("positive-plan.md", "negative-plan.md"):
        assert (fixture_dir / name).read_text().strip(), (
            f"{fixture_dir.name}/{name} is empty"
        )
