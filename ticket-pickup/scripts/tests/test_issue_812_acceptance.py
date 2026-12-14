import json
from pathlib import Path
from types import SimpleNamespace

import pickup_runner
import pytest

RUN_ID = "20260101T000000"


def _ctx(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(cwd=tmp_path / "repo", run_dir=tmp_path / "run")


@pytest.fixture(autouse=True)
def _config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    config = tmp_path / "config"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return config


def _marketplace(config: Path, source: object) -> None:
    (config / "plugins").mkdir(parents=True)
    (config / "plugins" / "known_marketplaces.json").write_text(
        json.dumps({"mp": {"source": source}})
    )


def test_ac1_runner_finds_record_in_reviewed_repo(tmp_path: Path) -> None:
    log = tmp_path / "repo" / "adversarial-review-log"
    log.mkdir(parents=True)
    (log / f"{RUN_ID}.json").write_text('{"outcome": "converged-clean"}')
    assert len(pickup_runner._review_records(_ctx(tmp_path), RUN_ID)) == 1


def test_ac2_halt_hint_names_record_outside_search_path(
    tmp_path: Path, _config: Path
) -> None:
    mp = tmp_path / "mp"
    (mp / "adversarial-review-log").mkdir(parents=True)
    record = mp / "adversarial-review-log" / f"{RUN_ID}.json"
    record.write_text("{}")
    _marketplace(_config, {"source": "directory", "path": str(mp)})
    halt = pickup_runner._review_incomplete(_ctx(tmp_path), "no-record", RUN_ID)
    assert str(record) in halt.hint


def test_ac2_halt_hint_plain_without_stray_record(tmp_path: Path) -> None:
    halt = pickup_runner._review_incomplete(_ctx(tmp_path), "no-record", RUN_ID)
    assert "Record found" not in halt.hint
