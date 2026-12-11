import json
import os
import stat
from pathlib import Path
from typing import Any

import ledger
import pytest
from normalize_diff import canonical_key, diff_snippet, snippet_fingerprint

PAYLOAD: Any = {
    "base_ref": "main",
    "round": 2,
    "files": [
        {
            "path": "a.py",
            "side": "new",
            "renamed_from": None,
            "hunks": [
                {
                    "start_line": 1,
                    "end_line": 6,
                    "content": [f"line {i}" for i in range(1, 7)],
                }
            ],
        }
    ],
}


def _curated(
    line: int,
    sid: str = "g1",
    severity: str = "high",
    category: str = "null-deref",
    **extra: Any,
) -> dict[str, Any]:
    return {
        "root_cause_category": category,
        "severity": severity,
        "title": f"t{line}",
        "explanation": "e",
        "suggestion": "s",
        "location": {
            "file": "a.py",
            "side": "new",
            "start_line": line,
            "end_line": line,
        },
        "sources": [{"reviewer": "generalist", "source_issue_id": sid, "round": 2}],
        **extra,
    }


def _key(issue: dict[str, Any]) -> str:
    loc = issue["location"]
    lines = diff_snippet(PAYLOAD, loc["file"], loc["start_line"], loc["end_line"])
    assert lines
    return canonical_key(
        loc["file"], issue["root_cause_category"], snippet_fingerprint(lines)
    )


def _entry(
    n: int,
    status: str = "open",
    key: str | None = None,
    reviewers: tuple[str, ...] = ("generalist",),
    severity: str = "high",
    **extra: Any,
) -> dict[str, Any]:
    return {
        "id": f"AR-R-{n:03d}",
        "canonical_key": key or f"sha1:prior{n}",
        "root_cause_category": "null-deref",
        "severity": severity,
        "title": "old",
        "explanation": "e",
        "suggestion": "s",
        "location": {"file": "a.py", "side": "new", "start_line": 1, "end_line": 1},
        "sources": [
            {"reviewer": r, "source_issue_id": f"{r}{n}", "round": 1} for r in reviewers
        ],
        "status": status,
        "first_seen_round": 1,
        "last_seen_round": 1,
        **extra,
    }


def _out(reviewer: str, *actions: tuple[str, str, str | None]) -> dict[str, Any]:
    return {
        "reviewer": reviewer,
        "prior_issue_actions": [
            {"issue_id": i, "disposition": d}
            | ({"replacement_source_issue_id": r} if r else {})
            for i, d, r in actions
        ],
    }


def _run(
    prior: list[dict[str, Any]],
    curated: list[dict[str, Any]],
    outputs: list[dict[str, Any]] | None = None,
    min_severity: str = "low",
    add_only: bool = False,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    new, summary = ledger.reconcile(
        prior, curated, PAYLOAD, outputs or [], 2, "R", min_severity, add_only
    )
    by_id = {e["id"]: e for e in new}
    assert len(by_id) == len(new)
    return by_id, summary


def _run_dir(
    tmp_path: Path, prior: list[dict[str, Any]], curated: Any, diff: Any = None
) -> list[str]:
    (tmp_path / "run.json").write_text(json.dumps({"run_id": "R"}))
    (tmp_path / "ledger.json").write_text(json.dumps(prior, indent=2))
    (tmp_path / "curated.json").write_text(
        curated
        if isinstance(curated, str)
        else json.dumps(
            {"curated_issues": curated, "round_summary": "r", "conflicts_resolved": []}
        )
    )
    (tmp_path / "diff.json").write_text(json.dumps(diff or {"diff_payload": PAYLOAD}))
    (tmp_path / "mc.json").write_text(json.dumps({"reviewer_outputs": []}))
    return [
        "reconcile",
        "--run-dir",
        str(tmp_path),
        "--round",
        "2",
        "--min-severity",
        "low",
        "--curated",
        str(tmp_path / "curated.json"),
        "--diff",
        str(tmp_path / "diff.json"),
        "--reviewer-outputs",
        str(tmp_path / "mc.json"),
    ]


def _main(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, Any]:
    rc = ledger.main(argv)
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    return rc, json.loads(lines[0])


def test_new_issue_id_continues_sequence() -> None:
    other = _entry(50) | {"id": "AR-X-050"}
    c = _curated(3, guidance_section="gs")
    by_id, summary = _run([_entry(7), other], [c])
    new = by_id["AR-R-008"]
    assert summary["added"] == ["AR-R-008"]
    assert new["status"] == "open"
    assert (new["first_seen_round"], new["last_seen_round"]) == (2, 2)
    assert new["canonical_key"] == _key(c)
    assert new["guidance_section"] == "gs"
    assert new["location"]["snippet_fingerprint"].startswith("sha1:")
    assert new["sources"] == c["sources"]


@pytest.mark.parametrize("status", ["accepted", "rejected", "deferred", "resolved"])
def test_exact_carry_forward(status: str) -> None:
    c = _curated(2, severity="critical")
    prior = _entry(3, status, key=_key(c), guidance_section="old-gs")
    by_id, summary = _run([prior], [c])
    e = by_id["AR-R-003"]
    assert len(by_id) == 1
    assert (e["status"], e["first_seen_round"], e["last_seen_round"]) == ("open", 1, 2)
    assert e["guidance_section"] == "old-gs"
    assert e["sources"] == prior["sources"] + c["sources"]
    assert e["severity"] == "critical"
    assert summary["carried"] == ["AR-R-003"]
    assert summary["added"] == []


def test_exact_match_beats_superseded() -> None:
    c = _curated(2, sid="g9")
    e1, e2 = _entry(1, "accepted", key=_key(c)), _entry(2, "accepted")
    outputs = [_out("generalist", ("AR-R-002", "superseded", "g9"))]
    by_id, summary = _run([e1, e2], [c], outputs)
    assert len(by_id) == 2
    assert by_id["AR-R-001"]["canonical_key"] == _key(c)
    assert by_id["AR-R-002"]["canonical_key"] == "sha1:prior2"
    assert by_id["AR-R-002"]["status"] == "open"
    assert sorted(summary["carried"]) == ["AR-R-001", "AR-R-002"]


def test_duplicate_claims_keep_ids_and_keys_unique() -> None:
    c = _curated(2, sid="g9")
    outputs = [
        _out(
            "generalist",
            ("AR-R-001", "superseded", "g9"),
            ("AR-R-002", "superseded", "g9"),
            ("AR-R-001", "still_applies", None),
        )
    ]
    by_id, _ = _run([_entry(1, "accepted"), _entry(2, "accepted")], [c], outputs)
    assert len(by_id) == 2
    assert by_id["AR-R-001"]["canonical_key"] == _key(c)
    assert by_id["AR-R-002"]["canonical_key"] == "sha1:prior2"
    assert by_id["AR-R-002"]["status"] == "open"
    assert len({e["canonical_key"] for e in by_id.values()}) == 2


def test_all_attributable_withdrew_ignores_non_rerun_source() -> None:
    prior = _entry(1, "accepted", reviewers=("generalist", "security"))
    outputs = [_out("generalist", ("AR-R-001", "withdrawn", None))]
    by_id, summary = _run([prior], [], outputs)
    assert by_id["AR-R-001"]["status"] == "withdrawn"
    assert by_id["AR-R-001"]["sources"] == prior["sources"]
    assert summary["withdrawn"] == ["AR-R-001"]


@pytest.mark.parametrize(
    "case",
    [
        "no-run-json",
        "no-run-id",
        "bad-ledger",
        "bad-reviewer-outputs",
        "bad-diff",
        "bad-min-severity",
        "round-zero",
        "round-negative",
    ],
)
def test_input_errors(
    case: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = _run_dir(tmp_path, [_entry(1)], [_curated(2)])
    ledger_path = tmp_path / "ledger.json"
    if case == "no-run-json":
        (tmp_path / "run.json").unlink()
    elif case == "no-run-id":
        (tmp_path / "run.json").write_text("{}")
    elif case == "bad-ledger":
        ledger_path.write_text('[{"id": "AR-R-001"}]')
    elif case == "bad-reviewer-outputs":
        (tmp_path / "mc.json").write_text("not json")
    elif case == "bad-diff":
        (tmp_path / "diff.json").unlink()
    elif case.startswith("round-"):
        argv[argv.index("--round") + 1] = "0" if case == "round-zero" else "-1"
    else:
        argv[argv.index("--min-severity") + 1] = "bogus"
    before = ledger_path.read_bytes()
    rc, out = _main(argv, capsys)
    assert rc == 1
    assert out["status"] == "error" and out["error"]
    assert "failure_mode" not in out
    assert ledger_path.read_bytes() == before


def test_superseded_transfers_id_to_new_key() -> None:
    c = _curated(4, sid="g9", category="logic-error", guidance_section="gs")
    outputs = [_out("generalist", ("AR-R-001", "superseded", "g9"))]
    by_id, summary = _run([_entry(1, "accepted")], [c], outputs)
    e = by_id["AR-R-001"]
    assert len(by_id) == 1
    assert e["canonical_key"] == _key(c) != "sha1:prior1"
    assert (e["title"], e["root_cause_category"]) == ("t4", "logic-error")
    assert e["location"]["start_line"] == 4
    assert e["guidance_section"] == "gs"
    assert (e["status"], e["first_seen_round"], e["last_seen_round"]) == ("open", 1, 2)
    assert [s["source_issue_id"] for s in e["sources"]] == ["generalist1", "g9"]
    assert summary["added"] == [] and summary["carried"] == ["AR-R-001"]


@pytest.mark.parametrize(
    ("status", "expected"), [("accepted", "open"), ("rejected", "rejected")]
)
def test_still_applies(status: str, expected: str) -> None:
    outputs = [_out("generalist", ("AR-R-001", "still_applies", None))]
    by_id, summary = _run([_entry(1, status)], [], outputs)
    assert by_id["AR-R-001"]["status"] == expected
    assert by_id["AR-R-001"]["last_seen_round"] == 2
    assert summary["carried"] == ["AR-R-001"]


def test_all_sources_withdrew_marks_withdrawn() -> None:
    prior = _entry(1, "open", reviewers=("generalist", "security"))
    outputs = [
        _out("generalist", ("AR-R-001", "withdrawn", None)),
        _out("security", ("AR-R-001", "withdrawn", None)),
    ]
    by_id, summary = _run([prior], [], outputs)
    assert by_id["AR-R-001"]["status"] == "withdrawn"
    assert summary["withdrawn"] == ["AR-R-001"]


@pytest.mark.parametrize(
    ("status", "rerun", "expected"),
    [
        ("accepted", "generalist", "resolved"),
        ("rejected", "generalist", "rejected"),
        ("accepted", "security", "accepted"),
    ],
)
def test_silent_rerun(status: str, rerun: str, expected: str) -> None:
    by_id, summary = _run([_entry(1, status)], [], [_out(rerun)])
    assert by_id["AR-R-001"]["status"] == expected
    assert summary["resolved"] == (["AR-R-001"] if expected == "resolved" else [])


def test_add_only_skips_existing_key() -> None:
    c = _curated(2)
    e1 = _entry(1, "accepted", key=_key(c))
    e2 = _entry(2, "accepted")
    outputs = [_out("generalist", ("AR-R-002", "withdrawn", None))]
    before = json.dumps([e1, e2])
    by_id, summary = _run([e1, e2], [c, _curated(5)], outputs, add_only=True)
    assert json.dumps([by_id["AR-R-001"], by_id["AR-R-002"]]) == before
    assert summary["added"] == ["AR-R-003"]
    assert summary["carried"] == summary["resolved"] == summary["withdrawn"] == []


def test_open_blocking_by_reviewer_honours_min_severity() -> None:
    prior = [
        _entry(1, reviewers=("generalist", "security"), severity="high"),
        _entry(2, reviewers=("generalist",), severity="low"),
        _entry(3, "accepted", reviewers=("security",), severity="critical"),
        _entry(4, reviewers=("generalist", "generalist"), severity="medium"),
    ]
    _, summary = _run(prior, [], min_severity="medium")
    assert summary["open_blocking_total"] == 2
    assert summary["open_blocking_by_reviewer"] == {"generalist": 2, "security": 1}


def test_reconcile_accepts_wrapped_curated_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    body = json.dumps(
        {
            "curated_issues": [_curated(2)],
            "round_summary": "r",
            "conflicts_resolved": [],
        }
    )
    argv = _run_dir(tmp_path, [], f"Here you go:\n{body}\nDone.")
    assert _main(argv, capsys)[0] == 0


@pytest.mark.parametrize("curated", ["not json", '{"curated_issues": "x"}'])
def test_invalid_meta_critic_output_fm8(
    curated: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = _run_dir(tmp_path, [_entry(1)], curated)
    before = (tmp_path / "ledger.json").read_bytes()
    rc, out = _main(argv, capsys)
    assert rc == 1
    assert (out["status"], out["failure_mode"]) == ("error", "FM-8")
    assert (tmp_path / "ledger.json").read_bytes() == before


@pytest.mark.parametrize("diff", [{"diff_payload": PAYLOAD}, PAYLOAD])
def test_canonical_key_matches_normalize_diff(
    diff: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = _run_dir(tmp_path, [], [_curated(3, category="logic-error")], diff)
    rc, out = _main(argv, capsys)
    assert (rc, out["status"], out["added"]) == (0, "ok", ["AR-R-001"])
    written = json.loads((tmp_path / "ledger.json").read_text())
    lines = diff_snippet(PAYLOAD, "a.py", 3, 3)
    assert lines == ["line 3"]
    fp = snippet_fingerprint(lines)
    assert written[0]["location"]["snippet_fingerprint"] == fp
    assert written[0]["canonical_key"] == canonical_key("a.py", "logic-error", fp)


def test_superseded_without_replacement_keeps_alive() -> None:
    outputs = [_out("generalist", ("AR-R-001", "superseded", "missing"))]
    by_id, summary = _run([_entry(1, "accepted")], [], outputs)
    assert by_id["AR-R-001"]["status"] == "open"
    assert by_id["AR-R-001"]["canonical_key"] == "sha1:prior1"
    assert summary["carried"] == ["AR-R-001"]


def test_withdrawn_reviewer_dropped_from_sources_when_alive() -> None:
    prior = _entry(1, "open", reviewers=("generalist", "security"))
    outputs = [
        _out("generalist", ("AR-R-001", "still_applies", None)),
        _out("security", ("AR-R-001", "withdrawn", None)),
    ]
    by_id, summary = _run([prior], [], outputs)
    e = by_id["AR-R-001"]
    assert e["status"] == "open"
    assert [s["reviewer"] for s in e["sources"]] == ["generalist"]
    assert summary["open_blocking_by_reviewer"] == {"generalist": 1}


def test_duplicate_curated_keys_stay_stable_across_rounds() -> None:
    dup = [_curated(2, sid="g1"), _curated(2, sid="g2")]
    first, _ = ledger.reconcile([], dup, PAYLOAD, [], 1, "R", "low", False)
    second, summary = ledger.reconcile(first, dup, PAYLOAD, [], 2, "R", "low", False)
    assert len(second) == len(first) == 2
    assert summary["added"] == []
    assert sorted(summary["carried"]) == sorted(e["id"] for e in first)


@pytest.mark.parametrize("status", ["resolved", "withdrawn"])
def test_action_on_terminal_entry_is_ignored(status: str) -> None:
    prior = _entry(1, status)
    outputs = [_out("generalist", ("AR-R-001", "still_applies", None))]
    by_id, summary = _run([prior], [], outputs)
    assert by_id["AR-R-001"] == prior
    assert summary["carried"] == []


def test_main_without_reviewer_outputs_resolves_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = _run_dir(tmp_path, [_entry(1, "accepted")], [])
    rc, out = _main(argv[: argv.index("--reviewer-outputs")], capsys)
    assert rc == 0
    assert out["resolved"] == []
    saved = json.loads((tmp_path / "ledger.json").read_text())
    assert saved[0]["status"] == "accepted"


@pytest.mark.parametrize("order", [1, -1])
def test_superseded_wins_over_other_reviewers_still_applies(order: int) -> None:
    c = _curated(4, sid="s9", category="logic-error")
    c["sources"] = [{"reviewer": "security", "source_issue_id": "s9", "round": 2}]
    prior = _entry(1, "accepted", reviewers=("generalist", "security"))
    outputs = [
        _out("generalist", ("AR-R-001", "still_applies", None)),
        _out("security", ("AR-R-001", "superseded", "s9")),
    ][::order]
    by_id, summary = _run([prior], [c], outputs)
    assert list(by_id) == ["AR-R-001"]
    assert by_id["AR-R-001"]["canonical_key"] == _key(c)
    assert summary["added"] == []


def test_withdrawn_reviewer_dropped_from_unclaimed_open_entry() -> None:
    prior = _entry(1, "open", reviewers=("generalist", "security"))
    outputs = [_out("generalist", ("AR-R-001", "withdrawn", None)), _out("security")]
    by_id, summary = _run([prior], [], outputs)
    assert by_id["AR-R-001"]["status"] == "open"
    assert [s["reviewer"] for s in by_id["AR-R-001"]["sources"]] == ["security"]
    assert summary["open_blocking_by_reviewer"] == {"security": 1}


def test_exact_carry_forward_merges_new_sources_and_drops_withdrawer() -> None:
    c = _curated(2, sid="s9")
    c["sources"] = [{"reviewer": "security", "source_issue_id": "s9", "round": 2}]
    prior = _entry(1, "accepted", key=_key(c))
    outputs = [_out("generalist", ("AR-R-001", "withdrawn", None)), _out("security")]
    by_id, summary = _run([prior], [c], outputs)
    assert by_id["AR-R-001"]["sources"] == c["sources"]
    assert summary["open_blocking_by_reviewer"] == {"security": 1}


def test_ledger_mode_follows_umask_and_existing_mode(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = _run_dir(tmp_path, [_entry(1)], [_curated(2)])
    ledger_path = tmp_path / "ledger.json"
    ledger_path.unlink()
    old = os.umask(0o022)
    try:
        assert _main(argv, capsys)[0] == 0
        assert stat.S_IMODE(ledger_path.stat().st_mode) == 0o644
        ledger_path.chmod(0o664)
        assert _main(argv, capsys)[0] == 0
        assert stat.S_IMODE(ledger_path.stat().st_mode) == 0o664
    finally:
        os.umask(old)


def _dup(line: int = 2) -> list[dict[str, Any]]:
    return [_curated(line, sid="g1"), _curated(line, sid="g2")]


def test_add_only_duplicate_incoming_keys_add_one_entry() -> None:
    by_id, summary = _run([], _dup(), add_only=True)
    assert len(by_id) == 1 and len(summary["added"]) == 1
    sids = {s["source_issue_id"] for s in next(iter(by_id.values()))["sources"]}
    assert sids == {"g1", "g2"}


def test_add_only_duplicate_incoming_keys_with_existing_entry() -> None:
    prior = _entry(1, "open", key=_key(_curated(2)))
    before = json.dumps(prior)
    by_id, summary = _run([prior], _dup(), add_only=True)
    assert json.dumps(by_id["AR-R-001"]) == before
    assert len(by_id) == 1 and summary["added"] == []


def test_add_only_duplicate_incoming_keys_reopen_merges_sources() -> None:
    prior = _entry(1, "resolved", key=_key(_curated(2)))
    by_id, summary = _run([prior], _dup(), add_only=True)
    assert len(by_id) == 1 and summary["added"] == []
    assert by_id["AR-R-001"]["status"] == "open"
    sids = {s["source_issue_id"] for s in by_id["AR-R-001"]["sources"]}
    assert sids == {"generalist1", "g1", "g2"}


@pytest.mark.parametrize("status", ["resolved", "withdrawn"])
def test_add_only_reopens_terminal_entry(status: str) -> None:
    c = _curated(2, severity="medium")
    prior = _entry(1, status, key=_key(c))
    by_id, summary = _run([prior], [c], add_only=True)
    e = by_id["AR-R-001"]
    assert e["status"] == "open"
    assert (e["first_seen_round"], e["last_seen_round"]) == (1, 2)
    assert (e["severity"], e["title"]) == ("medium", c["title"])
    assert {s["source_issue_id"] for s in e["sources"]} == {"generalist1", "g1"}
    assert summary["carried"] == ["AR-R-001"] and summary["added"] == []
    assert summary["open_blocking_total"] == 1


def test_add_only_prefers_live_entry_over_terminal() -> None:
    key = _key(_curated(2))
    resolved = _entry(1, "resolved", key=key)
    live = _entry(2, "open", key=key)
    by_id, summary = _run([resolved, live], [_curated(2)], add_only=True)
    assert by_id["AR-R-001"] == resolved
    assert by_id["AR-R-002"] == live
    assert summary["carried"] == summary["added"] == []


def test_add_only_below_min_severity_still_reopens() -> None:
    c = _curated(2, severity="low")
    prior = _entry(1, "resolved", key=_key(c))
    by_id, summary = _run([prior], [c], min_severity="high", add_only=True)
    assert by_id["AR-R-001"]["status"] == "open"
    assert summary["open_blocking_total"] == 0
