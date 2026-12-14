import json

import pickup_runner
import pytest


def _marketplaces(config, entries):
    (config / "plugins").mkdir(parents=True)
    (config / "plugins/known_marketplaces.json").write_text(json.dumps(entries))


@pytest.fixture(autouse=True)
def config(monkeypatch, tmp_path):
    path = tmp_path / "claude-config"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(path))
    return path


def test_ac1_directory_marketplace_adds_both_log_dirs(config, tmp_path):
    src = tmp_path / "checkout"
    _marketplaces(config, {"m": {"source": {"source": "directory", "path": str(src)}}})
    dirs = pickup_runner._review_log_dirs(tmp_path / "cwd")
    assert (src / "adversarial-review-log").resolve() in dirs
    assert (src / "adversarial-review/adversarial-review-log").resolve() in dirs


def test_ac1_non_directory_marketplace_ignored(config, tmp_path):
    src = tmp_path / "remote"
    _marketplaces(config, {"m": {"source": {"source": "github", "path": str(src)}}})
    dirs = pickup_runner._review_log_dirs(tmp_path / "cwd")
    assert (src / "adversarial-review-log").resolve() not in dirs


def test_ac4_cache_layout_dirs_still_found(config, tmp_path):
    flat = config / "plugins/cache/m/adversarial-review/adversarial-review-log"
    versioned = config / "plugins/cache/m/adversarial-review/1.0/adversarial-review-log"
    for d in (flat, versioned):
        d.mkdir(parents=True)
    dirs = pickup_runner._review_log_dirs(tmp_path / "cwd")
    assert flat.resolve() in dirs
    assert versioned.resolve() in dirs
