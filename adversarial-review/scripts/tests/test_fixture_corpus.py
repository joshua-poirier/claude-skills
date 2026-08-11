import json
import re
from pathlib import Path

import pytest
from normalize_diff import parse_diff

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
DOMAINS = REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"
AGENTS_DIR = REPO_ROOT / "adversarial-review" / "agents"

REQUIRED_META_KEYS = {
    "issue",
    "reviewer",
    "root_cause_category",
    "pattern",
    "positive",
    "negative",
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


@pytest.mark.parametrize("fixture_dir", _fixture_dirs(), ids=lambda p: p.name)
def test_fixture_reviewer_exists(fixture_dir: Path):
    meta = json.loads((fixture_dir / "meta.json").read_text())
    reviewer_file = AGENTS_DIR / f"{meta['reviewer']}.md"
    assert reviewer_file.is_file(), (
        f"{fixture_dir.name}: no such reviewer {meta['reviewer']}"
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
