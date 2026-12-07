import json
import pathlib
import re
import subprocess
import sys
from typing import Any

import pytest
from telemetry import record_call, record_child, summarize, tokens

_COUNT_KEYS = ("call_count", "failure_count", "working_set_bytes")


@pytest.fixture(autouse=True)
def _no_session_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """summarize() calls tokens(); keep tests off the live session transcript."""
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)


_ARTIFACT_FILENAMES = ("ticket.md", "implementation-plan.md", "self-improvement.md")


def test_record_call_writes_one_jsonl_line(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    record = record_call(
        run_dir=str(run_dir),
        phase="phase1",
        purpose="ticket-read",
        model="haiku",
        elapsed_s=1.5,
        prompt_bytes=200,
        output_bytes=50,
        status="success",
    )
    assert record == {
        "phase": "phase1",
        "purpose": "ticket-read",
        "model": "haiku",
        "elapsed_s": 1.5,
        "prompt_bytes": 200,
        "output_bytes": 50,
        "status": "success",
    }
    lines = (run_dir / "metrics.jsonl").read_text().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == record


def test_record_call_appends_across_calls(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    record_call(str(run_dir), "phase1", "ticket-read", "haiku", 1.0, 10, 10, "success")
    record_call(str(run_dir), "phase3", "archive", "haiku", 2.0, 20, 20, "success")
    lines = (run_dir / "metrics.jsonl").read_text().splitlines()
    assert len(lines) == 2


def test_record_call_creates_run_dir_if_missing(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "nested" / "run"
    record_call(str(run_dir), "phase1", "ticket-read", "haiku", 1.0, 10, 10, "success")
    assert (run_dir / "metrics.jsonl").exists()


def test_record_call_rejects_invalid_status(tmp_path: pathlib.Path) -> None:
    import pytest

    with pytest.raises(ValueError, match="status"):
        record_call(str(tmp_path / "run"), "phase1", "x", "haiku", 1.0, 1, 1, "bogus")


def test_record_call_schema_has_no_content_fields(tmp_path: pathlib.Path) -> None:
    """Locks the schema to identifiers/byte-counts only — the redaction
    requirement (no credentials/prompt/PR content in the metrics file) is
    satisfied by never having a text-content field to leak into, not by a
    redaction pass. A future field addition must update this test."""
    record = record_call(
        str(tmp_path / "run"),
        "phase1",
        "ticket-read",
        "haiku",
        1.0,
        10,
        10,
        "success",
        started_at="2026-01-01T00:00:00Z",
        ended_at="2026-01-01T00:00:01Z",
    )
    assert set(record.keys()) == {
        "phase",
        "purpose",
        "model",
        "elapsed_s",
        "prompt_bytes",
        "output_bytes",
        "status",
        "started_at",
        "ended_at",
    }


def test_summarize_counts_calls_and_sums_artifact_sizes_on_disk(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    run_dir = tmp_path / "run"
    context_dir = tmp_path / "context"
    context_dir.mkdir()
    record_call(str(run_dir), "phase1", "ticket-read", "haiku", 1.0, 10, 10, "success")
    record_call(str(run_dir), "phase3", "archive", "haiku", 2.0, 20, 20, "failure")
    (context_dir / "ticket.md").write_text("x" * 100)
    r = summarize(str(run_dir), str(context_dir))
    assert {k: r[k] for k in _COUNT_KEYS} == {
        "call_count": 2,
        "failure_count": 1,
        "working_set_bytes": 100,
    }


def test_summarize_missing_run_dir_and_context_dir_returns_zeroes(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The missing/failed-call case: a run that never recorded anything (e.g.
    telemetry was unavailable for the whole run) must not raise — the
    terminal summary always has a number to print."""
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    r = summarize(str(tmp_path / "never-created"), str(tmp_path / "never-created-ctx"))
    assert {k: r[k] for k in _COUNT_KEYS} == {
        "call_count": 0,
        "failure_count": 0,
        "working_set_bytes": 0,
    }


def test_summarize_ignores_blank_lines_in_metrics_file(tmp_path: pathlib.Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True)
    (run_dir / "metrics.jsonl").write_text(
        json.dumps({"status": "success"})
        + "\n\n"
        + json.dumps({"status": "failure"})
        + "\n"
    )
    result = summarize(str(run_dir), str(tmp_path / "no-context"))
    assert result["call_count"] == 2
    assert result["failure_count"] == 1


def test_summarize_skips_corrupted_line_but_still_counts_the_call(
    tmp_path: pathlib.Path,
) -> None:
    """A run killed/crashed mid-write leaves a truncated trailing JSON line.
    That line was clearly an attempted call (it must count toward
    call_count) but its status is unreadable, so it must not count toward
    failure_count, and it must never raise."""
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True)
    (run_dir / "metrics.jsonl").write_text(
        json.dumps({"status": "failure"}) + "\n" + '{"status": "fail'
    )
    result = summarize(str(run_dir), str(tmp_path / "no-context"))
    assert result["call_count"] == 2
    assert result["failure_count"] == 1


def test_summarize_ignores_artifact_files_that_do_not_exist(
    tmp_path: pathlib.Path,
) -> None:
    context_dir = tmp_path / "context"
    context_dir.mkdir()
    (context_dir / "ticket.md").write_text("abc")
    assert (
        summarize(str(tmp_path / "never-created"), str(context_dir))[
            "working_set_bytes"
        ]
        == 3
    )


def _run_cli(
    tmp_path: pathlib.Path, args: list[str]
) -> subprocess.CompletedProcess[str]:
    script = pathlib.Path(__file__).parent.parent / "telemetry.py"
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )


def test_cli_record_call_exits_0_and_prints_record(tmp_path: pathlib.Path) -> None:
    result = _run_cli(
        tmp_path,
        [
            "record-call",
            "--run-dir",
            "run",
            "--phase",
            "phase1",
            "--purpose",
            "ticket-read",
            "--model",
            "haiku",
            "--elapsed-s",
            "1.5",
            "--prompt-bytes",
            "10",
            "--output-bytes",
            "20",
            "--status",
            "success",
        ],
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["status"] == "success"


def test_cli_record_call_invalid_status_fails_soft(tmp_path: pathlib.Path) -> None:
    result = _run_cli(
        tmp_path,
        [
            "record-call",
            "--run-dir",
            "run",
            "--phase",
            "phase1",
            "--purpose",
            "x",
            "--model",
            "haiku",
            "--elapsed-s",
            "1.0",
            "--prompt-bytes",
            "1",
            "--output-bytes",
            "1",
            "--status",
            "bogus",
        ],
    )
    assert result.returncode == 0
    outcome = json.loads(result.stdout)
    assert outcome["status"] == "warning"
    assert "error" in outcome


def test_cli_summarize_on_missing_run_dir(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    result = _run_cli(tmp_path, ["summarize", "--run-dir", "never-created"])
    assert result.returncode == 0, result.stdout + result.stderr
    out = json.loads(result.stdout)
    assert {k: out[k] for k in _COUNT_KEYS} == {
        "call_count": 0,
        "failure_count": 0,
        "working_set_bytes": 0,
    }


_ZERO = {
    "input_tokens": 0,
    "output_tokens": 0,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
}


def _assistant(ts: str, mid: str, **usage: int) -> str:
    return json.dumps(
        {
            "type": "assistant",
            "timestamp": ts,
            "message": {"id": mid, "usage": {**_ZERO, **usage}},
        }
    )


def _setup_transcripts(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[pathlib.Path, pathlib.Path]:
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sid")
    projects = tmp_path / "projects"
    slug_dir = projects / "-work-repo"
    (slug_dir / "sid" / "subagents").mkdir(parents=True)
    (slug_dir / "sid.jsonl").write_text(
        "\n".join(
            [
                _assistant(
                    "2026-01-01T00:00:01.000Z", "a", input_tokens=10, output_tokens=1
                ),
                # duplicate message.id: counted once
                _assistant(
                    "2026-01-01T00:00:01.500Z", "a", input_tokens=10, output_tokens=1
                ),
                _assistant(
                    "2026-01-01T00:00:12.000Z",
                    "b",
                    output_tokens=5,
                    cache_read_input_tokens=7,
                ),
                # outside every window
                _assistant("2026-01-01T00:01:00.000Z", "c", input_tokens=100),
                json.dumps({"type": "user", "timestamp": "2026-01-01T00:00:01.000Z"}),
            ]
        )
    )
    (slug_dir / "sid" / "subagents" / "agent-x.jsonl").write_text(
        _assistant("2026-01-01T00:00:02.000Z", "d", cache_creation_input_tokens=3)
    )
    run_dir = tmp_path / "run"
    record_call(
        str(run_dir),
        "phase4",
        "adversarial-review-shim",
        "haiku",
        5.0,
        1,
        1,
        "success",
        started_at="2026-01-01T00:00:00Z",
        ended_at="2026-01-01T00:00:05Z",
    )
    record_call(
        str(run_dir),
        "phase5",
        "loop-review",
        "sonnet",
        5.0,
        1,
        1,
        "success",
        started_at="2026-01-01T00:00:10Z",
        ended_at="2026-01-01T00:00:15Z",
    )
    return projects, run_dir


def test_tokens_dedups_by_message_id_and_attributes_by_window(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir = _setup_transcripts(tmp_path, monkeypatch)
    r = tokens(str(run_dir), projects_dir=str(projects), cwd="/work/repo")
    assert r["by_phase"]["phase4"] == {
        **_ZERO,
        "input_tokens": 10,
        "output_tokens": 1,
        "cache_creation_input_tokens": 3,
    }
    assert r["by_phase"]["phase5"] == {
        **_ZERO,
        "output_tokens": 5,
        "cache_read_input_tokens": 7,
    }
    assert r["by_purpose"]["loop-review"] == r["by_phase"]["phase5"]
    assert r["unattributed"] == {**_ZERO, "input_tokens": 100}
    assert r["total"] == {
        "input_tokens": 110,
        "output_tokens": 6,
        "cache_creation_input_tokens": 3,
        "cache_read_input_tokens": 7,
    }


def test_tokens_streamed_duplicate_takes_max_usage_at_earliest_timestamp(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # one streamed response: early record has partial output_tokens, the later
    # one (inside phase5's window) has the full count
    projects, run_dir = _setup_transcripts(tmp_path, monkeypatch)
    main = projects / "-work-repo" / "sid.jsonl"
    main.write_text(
        main.read_text()
        + "\n"
        + _assistant("2026-01-01T00:00:03.000Z", "e", output_tokens=2)
        + "\n"
        + _assistant("2026-01-01T00:00:11.000Z", "e", output_tokens=50)
    )
    r = tokens(str(run_dir), projects_dir=str(projects), cwd="/work/repo")
    assert r["by_phase"]["phase4"]["output_tokens"] == 51
    assert r["by_phase"]["phase5"]["output_tokens"] == 5
    assert r["total"]["output_tokens"] == 56


def test_tokens_sums_usage_iterations_to_include_advisor_calls(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # top-level usage covers only the "message" iterations, not advisor_message
    projects, run_dir = _setup_transcripts(tmp_path, monkeypatch)
    main = projects / "-work-repo" / "sid.jsonl"
    rec = {
        "type": "assistant",
        "timestamp": "2026-01-01T00:00:13.000Z",
        "message": {
            "id": "adv",
            "usage": {
                **_ZERO,
                "input_tokens": 3,
                "iterations": [
                    {"type": "message", "input_tokens": 2},
                    {"type": "advisor_message", "input_tokens": 400},
                    {"type": "message", "input_tokens": 1},
                ],
            },
        },
    }
    main.write_text(main.read_text() + "\n" + json.dumps(rec))
    r = tokens(str(run_dir), projects_dir=str(projects), cwd="/work/repo")
    assert r["by_phase"]["phase5"]["input_tokens"] == 403
    assert r["total"]["input_tokens"] == 513


def test_tokens_skips_session_records_before_the_run_start(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # a prior /epic-pickup node in the same session must not count toward this run
    projects, run_dir = _setup_transcripts(tmp_path, monkeypatch)
    main = projects / "-work-repo" / "sid.jsonl"
    main.write_text(
        _assistant("2025-12-31T23:59:59.000Z", "prior", input_tokens=1000)
        + "\n"
        + main.read_text()
    )
    run_id_dir = tmp_path / "20260101T000000Z-ticket-518-123"
    run_dir.rename(run_id_dir)
    r = tokens(str(run_id_dir), projects_dir=str(projects), cwd="/work/repo")
    assert r["total"]["input_tokens"] == 110
    assert r["unattributed"] == {**_ZERO, "input_tokens": 100}
    # a run dir without a RUN_ID timestamp prefix applies no lower bound
    run_id_dir.rename(run_dir)
    r = tokens(str(run_dir), projects_dir=str(projects), cwd="/work/repo")
    assert r["total"]["input_tokens"] == 1110


@pytest.mark.parametrize("bad", ["../x", "/abs", "a/b", "*", ".."])
def test_tokens_rejects_session_id_that_is_not_a_plain_identifier(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", bad)
    r = tokens(str(tmp_path / "run"))
    assert r["tokens"] is None
    assert "invalid CLAUDE_CODE_SESSION_ID" in r["reason"]


def test_tokens_without_session_id_returns_null_with_reason(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    r = tokens(str(tmp_path / "run"))
    assert r["tokens"] is None
    assert "CLAUDE_CODE_SESSION_ID" in r["reason"]


def test_tokens_missing_transcript_returns_null(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, run_dir = _setup_transcripts(tmp_path, monkeypatch)
    r = tokens(str(run_dir), projects_dir=str(tmp_path / "nope"), cwd="/work/repo")
    assert r["tokens"] is None
    assert "transcript not found" in r["reason"]


def test_tokens_finds_transcript_by_session_id_when_cwd_slug_differs(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir = _setup_transcripts(tmp_path, monkeypatch)
    r = tokens(str(run_dir), projects_dir=str(projects), cwd="/somewhere/else")
    assert r["total"]["input_tokens"] == 110


def test_tokens_untimed_or_bad_timestamp_records_fall_into_unattributed(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir = _setup_transcripts(tmp_path, monkeypatch)
    # old-style record without timestamps, and one with unparseable values
    record_call(str(run_dir), "phase6", "x", "sonnet", 1.0, 1, 1, "success")
    record_call(
        str(run_dir),
        "phase7",
        "y",
        "sonnet",
        1.0,
        1,
        1,
        "success",
        started_at="garbage",
        ended_at="x",
    )
    # naive (offset-less) window and a corrupt trailing line are also untimed
    record_call(
        str(run_dir),
        "phase8",
        "z",
        "sonnet",
        1.0,
        1,
        1,
        "success",
        started_at="2026-01-01T00:00:00",
        ended_at="2026-01-01T00:00:05",
    )
    with (run_dir / "metrics.jsonl").open("a") as fh:
        fh.write('{"status": "fail')
    r = tokens(str(run_dir), projects_dir=str(projects), cwd="/work/repo")
    assert r["untimed_calls"] == 4
    assert "phase6" not in r["by_phase"]
    assert "phase7" not in r["by_phase"]
    assert r["total"]["input_tokens"] == 110


def test_tokens_skips_malformed_lines_but_keeps_the_rest(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir = _setup_transcripts(tmp_path, monkeypatch)
    main = projects / "-work-repo" / "sid.jsonl"
    no_ts = json.dumps(
        {"type": "assistant", "message": {"id": "e", "usage": {"input_tokens": 1}}}
    )
    bad_usage = json.dumps(
        {
            "type": "assistant",
            "timestamp": "2026-01-01T00:00:01Z",
            "message": {"id": "f", "usage": "oops"},
        }
    )
    main.write_text(main.read_text() + "\n" + no_ts + "\n" + bad_usage + "\nnot json")
    r = tokens(str(run_dir), projects_dir=str(projects), cwd="/work/repo")
    assert r["total"]["input_tokens"] == 110


def test_tokens_unrecognised_usage_shape_returns_null(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir = _setup_transcripts(tmp_path, monkeypatch)
    (projects / "-work-repo" / "sid" / "subagents" / "agent-x.jsonl").unlink()
    renamed = json.dumps(
        {
            "type": "assistant",
            "timestamp": "2026-01-01T00:00:01Z",
            "message": {"id": "a", "usage": {"in": 5}},
        }
    )
    (projects / "-work-repo" / "sid.jsonl").write_text(renamed)
    r = tokens(str(run_dir), projects_dir=str(projects), cwd="/work/repo")
    assert r["tokens"] is None


def test_summarize_handles_mixed_old_and_new_records(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    run_dir = tmp_path / "run"
    record_call(str(run_dir), "phase1", "a", "haiku", 1.0, 1, 1, "success")
    record_call(
        str(run_dir),
        "phase4",
        "b",
        "haiku",
        1.0,
        1,
        1,
        "failure",
        started_at="2026-01-01T00:00:00Z",
        ended_at="2026-01-01T00:00:01Z",
    )
    r = summarize(str(run_dir), str(tmp_path / "ctx"))
    assert (r["call_count"], r["failure_count"]) == (2, 1)
    assert r["tokens"]["tokens"] is None


def test_cli_record_call_writes_started_at_and_ended_at(
    tmp_path: pathlib.Path,
) -> None:
    result = _run_cli(
        tmp_path,
        [
            "record-call",
            *("--run-dir", "run", "--phase", "phase1", "--purpose", "x"),
            *("--model", "haiku", "--elapsed-s", "1"),
            *("--prompt-bytes", "1", "--output-bytes", "1", "--status", "success"),
            *("--started-at", "2026-01-01T00:00:00Z"),
            *("--ended-at", "2026-01-01T00:00:01Z"),
        ],
    )
    rec = json.loads(result.stdout)
    assert result.returncode == 0
    assert (rec["started_at"], rec["ended_at"]) == (
        "2026-01-01T00:00:00Z",
        "2026-01-01T00:00:01Z",
    )


def test_cli_tokens_prints_one_json_line_with_the_four_keys(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Path.home() -> tmp_path; the session-id glob finds the transcript
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sid")
    d = tmp_path / ".claude" / "projects" / "-any"
    d.mkdir(parents=True)
    (d / "sid.jsonl").write_text(
        _assistant("2026-01-01T00:00:01.000Z", "a", input_tokens=1)
    )
    record_call(
        str(tmp_path / "run"),
        "phase4",
        "x",
        "haiku",
        1.0,
        1,
        1,
        "success",
        started_at="2026-01-01T00:00:00Z",
        ended_at="2026-01-01T00:00:05Z",
    )
    result = _run_cli(tmp_path, ["tokens", "--run-dir", "run"])
    out = json.loads(result.stdout)
    assert result.returncode == 0
    assert len(result.stdout.splitlines()) == 1
    assert {"total", "by_phase", "by_purpose", "unattributed"} <= out.keys()
    assert out["by_phase"]["phase4"]["input_tokens"] == 1


def test_cli_tokens_without_session_id_prints_null_with_reason(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    out = json.loads(_run_cli(tmp_path, ["tokens", "--run-dir", "run"]).stdout)
    assert out["tokens"] is None
    assert "CLAUDE_CODE_SESSION_ID" in out["reason"]


def _metrics(tmp_path: pathlib.Path) -> list[dict]:
    lines = (tmp_path / "run" / "metrics.jsonl").read_text().splitlines()
    return [json.loads(ln) for ln in lines]


def test_start_end_appends_timed_record(tmp_path: pathlib.Path) -> None:
    started = _run_cli(
        tmp_path,
        ["start", "--run-dir", "run", "--phase", "phase4", "--purpose", "p-1"]
        + ["--model", "haiku", "--prompt-bytes", "12"],
    )
    assert started.returncode == 0
    assert json.loads(started.stdout) == {"status": "started"}
    ended = _run_cli(
        tmp_path,
        ["end", "--run-dir", "run", "--purpose", "p-1", "--status", "success"]
        + ["--output-bytes", "34"],
    )
    assert ended.returncode == 0
    rec = _metrics(tmp_path)[-1]
    reference = record_call(
        str(tmp_path / "ref"), "a", "b", "c", 0.0, 0, 0, "success", "s", "e"
    )
    assert set(rec) == set(reference)
    assert rec["elapsed_s"] >= 0
    for key in ("started_at", "ended_at"):
        assert re.fullmatch(r"\S+T\d\d:\d\d:\d\d\.\d{3}\+00:00", rec[key])
    assert (rec["phase"], rec["model"]) == ("phase4", "haiku")
    assert (rec["prompt_bytes"], rec["output_bytes"]) == (12, 34)
    assert json.loads(ended.stdout) == rec
    assert not (tmp_path / "run" / "pending-p-1.json").exists()


def test_end_malformed_pending_is_untimed(tmp_path: pathlib.Path) -> None:
    run = tmp_path / "run"
    run.mkdir()
    (run / "pending-p-1.json").write_text("{garbage")
    result = _run_cli(
        tmp_path,
        ["end", "--run-dir", "run", "--purpose", "p-1", "--status", "failure"],
    )
    assert result.returncode == 0
    recs = _metrics(tmp_path)
    assert len(recs) == 1
    assert "started_at" not in recs[0] and "ended_at" not in recs[0]
    assert (recs[0]["phase"], recs[0]["model"]) == ("unknown", "unknown")
    assert not (run / "pending-p-1.json").exists()


def test_end_without_start_is_untimed(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir = _setup_transcripts(tmp_path, monkeypatch)
    before = tokens(str(run_dir), projects_dir=str(projects), cwd="/work/repo")
    result = _run_cli(
        tmp_path,
        ["end", "--run-dir", "run", "--purpose", "p-1", "--status", "timeout"],
    )
    assert result.returncode == 0
    rec = _metrics(tmp_path)[-1]
    assert "started_at" not in rec and "ended_at" not in rec
    assert rec["elapsed_s"] == 0.0
    after = tokens(str(run_dir), projects_dir=str(projects), cwd="/work/repo")
    assert after["untimed_calls"] == before["untimed_calls"] + 1


def test_end_bad_status_warns(tmp_path: pathlib.Path) -> None:
    result = _run_cli(
        tmp_path, ["end", "--run-dir", "run", "--purpose", "x", "--status", "bogus"]
    )
    assert result.returncode == 0
    assert json.loads(result.stdout)["status"] == "warning"


def test_usage_error_warns_for_mutating_and_fails_for_read_only(
    tmp_path: pathlib.Path,
) -> None:
    result = _run_cli(
        tmp_path,
        ["start", "--run-dir", "run", "--phase", "p", "--purpose", "x"]
        + ["--model", "m", "--prompt-bytes", ""],
    )
    assert result.returncode == 0
    assert json.loads(result.stdout)["status"] == "warning"
    assert _run_cli(tmp_path, ["tokens"]).returncode == 2


def test_start_rejects_path_purpose(tmp_path: pathlib.Path) -> None:
    before = sorted(tmp_path.rglob("*"))
    result = _run_cli(
        tmp_path,
        ["start", "--run-dir", str(tmp_path / "run"), "--phase", "p"]
        + ["--purpose", "../x", "--model", "m"],
    )
    assert result.returncode == 0
    assert json.loads(result.stdout)["status"] == "warning"
    assert sorted(tmp_path.rglob("*")) == before


def _child_log(tmp_path: pathlib.Path, events: list[dict[str, Any]]) -> pathlib.Path:
    log = tmp_path / f"child-{len(list(tmp_path.glob('child-*.jsonl')))}.jsonl"
    log.write_text("\n".join(json.dumps(e) for e in events))
    return log


def _child_events(sid: str = "c1", **usage: int) -> list[dict[str, Any]]:
    return [
        {"type": "system", "subtype": "init", "session_id": sid},
        {
            "type": "result",
            "is_error": False,
            "usage": usage,
            "modelUsage": {"m": {}},
            "total_cost_usd": 0.5,
        },
    ]


_CHILD_SPAN = ("2026-01-01T00:00:20Z", "2026-01-01T00:00:30Z")


def _controller_only(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[pathlib.Path, pathlib.Path, dict[str, Any]]:
    projects, run_dir = _setup_transcripts(tmp_path, monkeypatch)
    base = tokens(str(run_dir), projects_dir=str(projects), cwd="/work/repo")
    return projects, run_dir, base


def _tok(projects: pathlib.Path, run_dir: pathlib.Path) -> dict[str, Any]:
    return tokens(str(run_dir), projects_dir=str(projects), cwd="/work/repo")


def _add_child(
    run_dir: pathlib.Path,
    log: pathlib.Path,
    session_id: str | None = None,
    phase: str = "phase6",
    purpose: str = "acceptance-criteria",
) -> dict[str, Any]:
    return record_child(
        str(run_dir), phase, purpose, "sonnet", str(log), *_CHILD_SPAN, session_id
    )


def test_tokens_controller_only_unchanged(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir = _setup_transcripts(tmp_path, monkeypatch)
    r = _tok(projects, run_dir)
    assert r["total"] == {
        "input_tokens": 110,
        "output_tokens": 6,
        "cache_creation_input_tokens": 3,
        "cache_read_input_tokens": 7,
    }
    assert r["by_phase"]["phase4"] == {
        **_ZERO,
        "input_tokens": 10,
        "output_tokens": 1,
        "cache_creation_input_tokens": 3,
    }
    assert r["by_phase"]["phase5"] == {
        **_ZERO,
        "output_tokens": 5,
        "cache_read_input_tokens": 7,
    }
    assert r["by_purpose"]["loop-review"] == r["by_phase"]["phase5"]
    assert r["unattributed"] == {**_ZERO, "input_tokens": 100}
    assert r["untimed_calls"] == 0
    assert r["controller"] == r["total"]
    assert r["children"] == _ZERO


def test_record_child_writes_record(tmp_path: pathlib.Path) -> None:
    log = _child_log(tmp_path, _child_events(input_tokens=3))
    run = tmp_path / "run"
    rec = record_child(
        str(run),
        "phase5",
        "loop-review",
        "sonnet",
        str(log),
        "2026-01-01T00:00:20Z",
        "2026-01-01T00:00:30Z",
    )
    assert rec["session_id"] == "c1"
    assert rec["status"] == "success"
    assert rec["elapsed_s"] == 10.0
    assert rec["usage"] == {"input_tokens": 3}
    assert rec["total_cost_usd"] == 0.5
    last = (run / "metrics.jsonl").read_text().splitlines()[-1]
    assert json.loads(last) == rec


def test_record_child_killed_uses_preassigned_session_id(
    tmp_path: pathlib.Path,
) -> None:
    log = _child_log(tmp_path, [])
    log.write_text("garbage")
    rec = _add_child(tmp_path / "run", log, session_id="c9")
    assert rec["session_id"] == "c9"
    assert rec["status"] == "failure"
    assert rec["usage"] is None


def test_record_child_bad_timestamp_raises(tmp_path: pathlib.Path) -> None:
    log = _child_log(tmp_path, _child_events())
    with pytest.raises(ValueError):
        record_child(
            str(tmp_path / "run"),
            "p",
            "u",
            "m",
            str(log),
            "nope",
            "2026-01-01T00:00:30Z",
        )


def test_tokens_counts_child_transcript(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir, base = _controller_only(tmp_path, monkeypatch)
    child_dir = projects / "-work-child"
    (child_dir / "c1" / "subagents").mkdir(parents=True)
    (child_dir / "c1.jsonl").write_text(
        _assistant("2026-01-01T00:00:21.000Z", "x", input_tokens=40)
    )
    (child_dir / "c1" / "subagents" / "agent-y.jsonl").write_text(
        _assistant("2026-01-01T00:00:22.000Z", "y", output_tokens=2)
    )
    log = _child_log(tmp_path, [])
    log.write_text("")
    _add_child(run_dir, log, session_id="c1")
    r = _tok(projects, run_dir)
    assert r["children"] == {**_ZERO, "input_tokens": 40, "output_tokens": 2}
    assert r["controller"] == base["total"]
    assert r["total"]["input_tokens"] == 150
    assert r["by_phase"]["phase6"] == r["children"]
    assert r["by_purpose"]["acceptance-criteria"] == r["children"]


def test_tokens_child_without_transcript_uses_usage(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir, _ = _controller_only(tmp_path, monkeypatch)
    _add_child(
        run_dir,
        _child_log(tmp_path, _child_events(input_tokens=7, cache_read_input_tokens=1)),
    )
    assert _tok(projects, run_dir)["children"] == {
        **_ZERO,
        "input_tokens": 7,
        "cache_read_input_tokens": 1,
    }


def test_tokens_killed_child_without_transcript_counts_zero(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir, base = _controller_only(tmp_path, monkeypatch)
    log = _child_log(tmp_path, [])
    log.write_text("garbage")
    _add_child(run_dir, log, session_id="c9")
    r = _tok(projects, run_dir)
    assert r["children"] == _ZERO
    assert r["controller"] == base["total"]
    assert r["total"] == base["total"]


def _raw_child_row(run_dir: pathlib.Path, **fields: Any) -> None:
    row = {
        "phase": "p",
        "purpose": "u",
        "started_at": _CHILD_SPAN[0],
        "ended_at": _CHILD_SPAN[1],
        **fields,
    }
    with (run_dir / "metrics.jsonl").open("a") as f:
        f.write(json.dumps(row) + "\n")


@pytest.mark.parametrize("bad", ["../x", "abc\n", 123])
def test_tokens_child_invalid_session_id_never_globbed(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, bad: Any
) -> None:
    projects, run_dir, _ = _controller_only(tmp_path, monkeypatch)
    _raw_child_row(run_dir, session_id=bad, usage={"input_tokens": 5})
    assert _tok(projects, run_dir)["children"]["input_tokens"] == 5


def test_tokens_child_malformed_usage_counts_zero(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir, _ = _controller_only(tmp_path, monkeypatch)
    _raw_child_row(
        run_dir,
        session_id=None,
        usage={"input_tokens": "x", "output_tokens": True},
    )
    assert _tok(projects, run_dir)["children"] == _ZERO


def test_tokens_without_controller_transcript_still_null(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir, _ = _controller_only(tmp_path, monkeypatch)
    _add_child(run_dir, _child_log(tmp_path, _child_events(input_tokens=7)))
    (projects / "-work-repo" / "sid.jsonl").unlink()
    assert _tok(projects, run_dir)["tokens"] is None


_CHILD_ARGS = [
    "record-child",
    "--run-dir",
    "run",
    "--phase",
    "phase5",
    "--purpose",
    "loop-review",
    "--model",
    "sonnet",
    "--log",
    "child.jsonl",
    "--started-at",
    "2026-01-01T00:00:20Z",
    "--ended-at",
    "2026-01-01T00:00:30Z",
]


def test_cli_record_child_prints_record(tmp_path: pathlib.Path) -> None:
    (tmp_path / "child.jsonl").write_text(
        "\n".join(json.dumps(e) for e in _child_events(input_tokens=3))
    )
    result = _run_cli(tmp_path, [*_CHILD_ARGS, "--session-id", "c1"])
    assert result.returncode == 0, result.stdout + result.stderr
    out = json.loads(result.stdout)
    assert out["session_id"] == "c1"
    assert out["status"] == "success"
    assert out["elapsed_s"] == 10.0


def test_cli_record_child_bad_args_fails_soft(tmp_path: pathlib.Path) -> None:
    missing_log = _CHILD_ARGS[:9] + _CHILD_ARGS[11:]
    result = _run_cli(tmp_path, missing_log)
    assert result.returncode == 0
    assert json.loads(result.stdout)["status"] == "warning"


def test_cli_record_child_bad_timestamp_fails_soft(tmp_path: pathlib.Path) -> None:
    args = [*_CHILD_ARGS]
    args[args.index("--started-at") + 1] = "nope"
    result = _run_cli(tmp_path, args)
    assert result.returncode == 0
    assert json.loads(result.stdout)["status"] == "warning"


def test_tokens_child_unreadable_transcript_falls_back_to_usage(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir, base = _controller_only(tmp_path, monkeypatch)
    (projects / "-work-child" / "c1.jsonl").mkdir(parents=True)
    log = _child_log(tmp_path, _child_events("c1", input_tokens=7))
    _add_child(run_dir, log)
    r = _tok(projects, run_dir)
    assert r["children"] == {**_ZERO, "input_tokens": 7}
    assert r["controller"] == base["total"]


def test_tokens_child_row_without_phase_is_ignored(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir, base = _controller_only(tmp_path, monkeypatch)
    with (run_dir / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({"session_id": "c1", "usage": {"input_tokens": 5}}) + "\n")
    r = _tok(projects, run_dir)
    assert None not in r["by_phase"]
    assert r["children"] == _ZERO
    assert r["total"] == base["total"]


def test_tokens_child_transcript_without_usage_falls_back_to_usage(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects, run_dir, _ = _controller_only(tmp_path, monkeypatch)
    child_dir = projects / "-work-child"
    child_dir.mkdir()
    (child_dir / "c1.jsonl").write_text(json.dumps({"type": "user"}))
    _add_child(run_dir, _child_log(tmp_path, _child_events("c1", input_tokens=99)))
    assert _tok(projects, run_dir)["children"]["input_tokens"] == 99
