import json
import pathlib
import subprocess
import sys

from analyze_run_metrics import compute_ar_stats, discover_records

SCRIPT = pathlib.Path(__file__).parent.parent / "abort_record.py"
RUN_ID = "20260101T000000"


def _write_run_json(cwd):
    run_dir = cwd / ".adversarial-review"
    run_dir.mkdir()
    run_json = {"run_id": RUN_ID, "mode": "apply", "base_ref": "main", "head_sha": "a1"}
    (run_dir / "run.json").write_text(json.dumps(run_json))


def _run(cwd, reason="cannot-continue"):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--reason", reason, "--root", str(cwd / "dest")],
        cwd=cwd,
        capture_output=True,
        text=True,
    )


def _log_path(cwd):
    return cwd / "dest" / "adversarial-review-log" / f"{RUN_ID}.json"


def test_writes_incomplete_record(tmp_path):
    _write_run_json(tmp_path)

    result = _run(tmp_path)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(_log_path(tmp_path))
    record = json.loads(_log_path(tmp_path).read_text())
    assert record["outcome"] == "incomplete"
    assert record["mode"] == "apply"
    assert record["detail"] == {
        "abort_reason": "cannot-continue",
        "base_ref": "main",
        "head_sha": "a1",
    }


def test_unknown_reason_rejected(tmp_path):
    _write_run_json(tmp_path)

    result = _run(tmp_path, reason="gave-up")

    assert result.returncode == 2
    assert not (tmp_path / "dest").exists()


def test_missing_run_json_fails(tmp_path):
    result = _run(tmp_path)

    assert result.returncode != 0
    assert "run.json" in result.stderr
    assert not (tmp_path / "dest").exists()


def test_analyzer_reads_abort_record(tmp_path):
    _write_run_json(tmp_path)
    _run(tmp_path)

    records, _ = discover_records([str(tmp_path / "dest")])

    stats = compute_ar_stats(records["adversarial-review"])
    assert stats["outcomes"]["incomplete"] == 1


def test_root_defaults_to_cwd(tmp_path):
    _write_run_json(tmp_path)

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--reason", "cannot-continue"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )

    expected = tmp_path / "adversarial-review-log" / f"{RUN_ID}.json"
    assert result.returncode == 0, result.stderr
    assert expected.exists()
    assert f"adversarial-review-log/{RUN_ID}.json" in result.stdout
