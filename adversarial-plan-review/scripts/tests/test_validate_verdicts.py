import json
from pathlib import Path
from typing import Any

import pytest
from validate_verdicts import main, validate_verdicts


def _v(verdict: str, evidence: Any = ..., **kw: Any) -> dict[str, Any]:
    v: dict[str, Any] = {
        "issue_id": kw.pop("issue_id", "APR-1-001"),
        "verdict": verdict,
        "root_cause_category": "scope",
        "justification": "because",
        **kw,
    }
    if evidence is not ...:
        v["evidence"] = evidence
    return v


def _run(
    verdicts: list[Any],
    tmp_path: Path,
    plan: str = "alpha beta gamma",
    ticket_body: str | None = None,
) -> dict[str, Any]:
    return validate_verdicts(verdicts, plan, ticket_body, tmp_path)


def _pq(value: Any) -> dict[str, Any]:
    return {"kind": "plan-quote", "value": value}


def test_plan_quote_match_with_whitespace_variance(tmp_path: Path) -> None:
    out = _run(
        [_v("rejected", _pq("alpha   beta\n gamma"))],
        tmp_path,
        plan="x alpha beta\ngamma y",
    )
    assert out["verdict_detail"][0]["evidence_ok"] is True
    assert out["unsupported_rejections"] == 0


def test_plan_quote_not_in_plan(tmp_path: Path) -> None:
    out = _run([_v("rejected", _pq("nope"))], tmp_path)
    assert out["verdict_detail"][0]["evidence_ok"] is False
    assert out["unsupported_rejections"] == 1


@pytest.mark.parametrize("evidence", [..., "str", ["x"], None])
def test_rejected_missing_or_non_dict_evidence(tmp_path: Path, evidence: Any) -> None:
    out = _run([_v("rejected", evidence)], tmp_path)
    assert out["verdict_detail"][0]["evidence_ok"] is False
    assert out["unsupported_rejections"] == 1


def test_deferred_evidence_rules(tmp_path: Path) -> None:
    out = _run(
        [
            _v("deferred", issue_id="A"),
            _v("deferred", _pq("nope"), issue_id="B"),
        ],
        tmp_path,
    )
    assert [d["evidence_ok"] for d in out["verdict_detail"]] == [True, False]
    assert out["unsupported_rejections"] == 0


def test_ticket_quote(tmp_path: Path) -> None:
    ev = {"kind": "ticket-quote", "value": "must  do\nit"}
    assert (
        _run([_v("rejected", ev)], tmp_path, ticket_body="we must do it")[
            "unsupported_rejections"
        ]
        == 0
    )
    out = _run([_v("rejected", ev)], tmp_path, ticket_body=None)
    assert out["unsupported_rejections"] == 1


def test_repo_ref(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("hi")
    outside = tmp_path.parent / f"{tmp_path.name}-outside.txt"
    outside.write_text("x")
    values = {
        "README.md:3": True,
        "README.md:3-5": True,
        "README.md": True,
        "missing.md": False,
        "../outside": False,
        str(tmp_path / "README.md"): False,
        str(outside): False,
    }
    verdicts = [
        _v("rejected", {"kind": "repo-ref", "value": val}, issue_id=str(i))
        for i, val in enumerate(values)
    ]
    out = _run(verdicts, tmp_path)
    assert [d["evidence_ok"] for d in out["verdict_detail"]] == list(values.values())


def test_repo_ref_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    target = tmp_path / "secret.txt"
    target.write_text("x")
    (root / "link").symlink_to(target)
    ev = {"kind": "repo-ref", "value": "link"}
    out = validate_verdicts([_v("rejected", ev)], "p", None, root)
    assert out["unsupported_rejections"] == 1


def test_unknown_kind_empty_value_and_filtering(tmp_path: Path) -> None:
    out = _run(
        [
            _v("rejected", {"kind": "vibes", "value": "alpha"}, issue_id="A"),
            _v("rejected", _pq(""), issue_id="B"),
            _v("accepted", issue_id="C"),
            _v("modified", issue_id="D"),
        ],
        tmp_path,
    )
    assert [d["issue_id"] for d in out["verdict_detail"]] == ["A", "B"]
    assert out["unsupported_rejections"] == 2


def test_malformed_shapes_fail_closed_per_verdict(tmp_path: Path) -> None:
    good = _v("rejected", _pq("alpha"), issue_id="GOOD")
    out = _run(
        [
            _v("rejected", _pq(123), issue_id="a"),
            _v("rejected", _pq(None), issue_id="b"),
            _v("rejected", {"kind": ["x"], "value": "alpha"}, issue_id="c"),
            _v("rejected", {"kind": "repo-ref", "value": "a\x00b"}, issue_id="d"),
            "not-a-dict",
            _v("rejected", _pq("alpha"), issue_id="e", justification=None),
            good,
        ],
        tmp_path,
    )
    by_id = {d["issue_id"]: d for d in out["verdict_detail"]}
    assert list(by_id) == ["a", "b", "c", "d", "e", "GOOD"]
    assert [by_id[k]["evidence_ok"] for k in "abcd"] == [False] * 4
    assert by_id["e"]["evidence_ok"] is True
    assert by_id["e"]["justification"] == ""
    assert by_id["GOOD"]["evidence_ok"] is True
    assert out["unsupported_rejections"] == 4


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("alphabet " * 60, " ".join(["alphabet"] * 33) + "…"),
        ("alphabet\n" * 60, "\n".join(["alphabet"] * 33) + "…"),
        ("x" * 500, "x" * 299 + "…"),
        ("x" * 300, "x" * 300),
    ],
)
def test_justification_cap(tmp_path: Path, text: str, expected: str) -> None:
    out = _run([_v("rejected", _pq("alpha"), justification=text)], tmp_path)
    assert out["verdict_detail"][0]["justification"] == expected


def test_non_list_verdicts_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        validate_verdicts({"a": 1}, "p", None, tmp_path)  # type: ignore[arg-type]


def _cli(tmp_path: Path, verdicts_text: str, *extra: str) -> list[str]:
    vf = tmp_path / "v.json"
    vf.write_text(verdicts_text)
    pf = tmp_path / "plan.md"
    pf.write_text("alpha beta")
    return [
        "--verdicts",
        str(vf),
        "--plan",
        str(pf),
        "--repo-root",
        str(tmp_path),
        *extra,
    ]


def test_cli_success(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    tf = tmp_path / "t.txt"
    tf.write_text("ticket words")
    verdicts = [
        _v("rejected", {"kind": "ticket-quote", "value": "ticket words"}),
        _v("rejected", _pq("nope"), issue_id="B"),
    ]
    argv = _cli(tmp_path, json.dumps({"verdicts": verdicts}), "--ticket-body", str(tf))
    assert main(argv) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    out = json.loads(lines[0])
    assert set(out) == {"unsupported_rejections", "verdict_detail"}
    assert out["unsupported_rejections"] == 1


@pytest.mark.parametrize(
    "text", ["{not json", "{}", '{"verdicts": "x"}', '{"verdicts": {"a": 1}}', "[]"]
)
def test_cli_bad_input_returns_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str
) -> None:
    assert main(_cli(tmp_path, text)) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.strip()


def test_cli_missing_verdicts_file_returns_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = _cli(tmp_path, "{}")
    argv[1] = str(tmp_path / "nope.json")
    assert main(argv) == 2
    assert capsys.readouterr().err.strip()


def _ledger_cli(
    tmp_path: Path,
    verdicts: Any,
    ledger: Any,
    run: str | None = None,
    summary: Path | None = None,
) -> list[str]:
    argv = _cli(tmp_path, json.dumps(verdicts))
    lf = tmp_path / "ledger.json"
    lf.write_text(json.dumps(ledger))
    argv += ["--ledger", str(lf)]
    if run is not None:
        rf = tmp_path / "run.json"
        rf.write_text(run)
        argv += ["--run-json", str(rf)]
    if summary is not None:
        argv += ["--summary-out", str(summary)]
    return argv


def _out(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    return json.loads(capsys.readouterr().out)


def test_cli_without_ledger_keys_unchanged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = _cli(tmp_path, json.dumps({"verdicts": [_v("accepted")]}))
    assert main(argv) == 0
    assert set(_out(capsys)) == {"unsupported_rejections", "verdict_detail"}


def test_cli_ledger_missing_verdict_no_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = tmp_path / "s.md"
    ledger = [{"id": "A", "title": "ta"}, {"id": "B", "title": "tb"}]
    verdicts = {"verdicts": [_v("accepted", issue_id="A")]}
    argv = _ledger_cli(tmp_path, verdicts, ledger, "{}", summary)
    assert main(argv) == 0
    out = _out(capsys)
    assert out["missing_verdicts"] == [{"id": "B", "title": "tb"}]
    assert "summary" not in out
    assert not summary.exists()


def test_cli_ledger_counts_and_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    verdicts = [
        _v("accepted", issue_id="APR-1-002", title="t2", implementer_notes="n2"),
        _v("rejected", issue_id="APR-1-001", title="t1", justification="j1"),
        _v("modified", issue_id="APR-1-004", title="t4", implementer_notes="n4"),
        _v("deferred", issue_id="APR-1-003", title="t3", justification="j3"),
    ]
    ledger = [{"id": v["issue_id"], "title": v["title"]} for v in verdicts]
    summary = tmp_path / "s.md"
    run = json.dumps({"run_id": "R", "plan_path": "/p.md"})
    argv = _ledger_cli(tmp_path, {"verdicts": verdicts}, ledger, run, summary)
    assert main(argv) == 0
    out = _out(capsys)
    assert out["verdict_counts"] == {
        "accepted": 1,
        "modified": 1,
        "rejected": 1,
        "deferred": 1,
    }
    assert out["missing_verdicts"] == []
    assert out["summary"] == str(summary)
    assert summary.read_text(encoding="utf-8") == (
        "## Plan Revision Summary\n"
        "Run: R | Plan: /p.md\n"
        "\n"
        "Accepted: 1 | Modified: 1 | Pushed-back: 1 | Deferred: 1\n"
        "\n"
        "### Per-Finding Verdicts\n"
        "\n"
        "**APR-1-001** [rejected] t1\n"
        "  j1\n"
        "\n"
        "**APR-1-002** [accepted] t2\n"
        "  n2\n"
        "\n"
        "**APR-1-003** [deferred] t3\n"
        "  j3\n"
        "\n"
        "**APR-1-004** [modified] t4\n"
        "  n4\n"
        "\n"
        "---\n"
        "Verdicts written to .adversarial-plan-review/verdicts-round-1.json\n"
    )


def test_cli_bad_ledger_or_run_json_returns_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    verdicts = {"verdicts": [_v("accepted", issue_id="A")]}
    argv = _ledger_cli(tmp_path, verdicts, [])
    argv[-1] = str(tmp_path / "nope.json")
    assert main(argv) == 2
    assert main(_ledger_cli(tmp_path, verdicts, [], "{not json")) == 2
    assert main(_ledger_cli(tmp_path, verdicts, [], "[]")) == 2
    assert capsys.readouterr().err.strip()


def test_cli_run_json_requires_ledger(tmp_path: Path) -> None:
    argv = _cli(tmp_path, json.dumps({"verdicts": []}), "--run-json", "x")
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2


def test_cli_ledger_edge_cases(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ledger = [{"id": "A", "title": "ta"}]
    summary = tmp_path / "s.md"

    def go(verdicts: Any, led: Any = ledger, out: Path | None = summary) -> int:
        return main(_ledger_cli(tmp_path, verdicts, led, "{}", out))

    extra = {"verdicts": [_v("accepted", issue_id="A"), _v("rejected", issue_id="Z")]}
    assert go(extra) == 0
    o = _out(capsys)
    assert o["missing_verdicts"] == []
    assert o["verdict_counts"]["rejected"] == 1
    assert "**Z** [rejected]" in summary.read_text(encoding="utf-8")

    dup = {"verdicts": [_v("accepted", issue_id="A"), _v("modified", issue_id="A")]}
    assert go(dup) == 0
    o = _out(capsys)
    assert o["missing_verdicts"] == []
    assert o["verdict_counts"]["accepted"] == 1
    assert o["verdict_counts"]["modified"] == 1

    summary.unlink()
    assert go({"verdicts": [_v("weird", issue_id="A")]}) == 0
    o = _out(capsys)
    assert sum(o["verdict_counts"].values()) == 0
    assert o["missing_verdicts"] == [{"id": "A", "title": "ta"}]
    assert not summary.exists()

    assert (
        go({"verdicts": [_v("weird", issue_id="A"), _v("accepted", issue_id="A")]}) == 0
    )
    assert "**A** [weird] (untitled)\n\n" in summary.read_text(encoding="utf-8")

    assert go({"verdicts": [_v("accepted", issue_id="A")]}, [{"id": 1}]) == 2
    assert go([]) == 2
    assert go({"x": 1}) == 2
    capsys.readouterr()
    for bad in ("s", {"issue_id": "A"}, {"issue_id": 1, "verdict": "accepted"}):
        summary.unlink(missing_ok=True)
        assert go({"verdicts": [bad]}) == 0
        assert _out(capsys)["missing_verdicts"] == [{"id": "A", "title": "ta"}]
        assert not summary.exists()

    assert go({"verdicts": ["s", {"issue_id": "A"}, _v("accepted", issue_id="A")]}) == 0
    assert _out(capsys)["verdict_counts"]["accepted"] == 1
    assert "**A** [accepted]" in summary.read_text(encoding="utf-8")

    assert go({"verdicts": [_v("accepted", issue_id="A")]}) == 0
    assert "**A** [accepted]" in summary.read_text(encoding="utf-8")
    capsys.readouterr()

    assert go({"verdicts": []}) == 0
    o = _out(capsys)
    assert o["missing_verdicts"] == [{"id": "A", "title": "ta"}]
    assert "summary" not in o

    assert go({"verdicts": [_v("accepted", issue_id="A")]}, out=tmp_path) == 2


def test_null_title_renders_untitled(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = tmp_path / "s.md"
    ledger = [{"id": "A", "title": None}, {"id": "B"}]
    verdicts = {"verdicts": [_v("accepted", issue_id="A", title=None)]}
    assert main(_ledger_cli(tmp_path, verdicts, ledger, "{}", summary)) == 0
    assert _out(capsys)["missing_verdicts"] == [{"id": "B", "title": "(untitled)"}]
    ledger = ledger[:1]
    assert main(_ledger_cli(tmp_path, verdicts, ledger, "{}", summary)) == 0
    assert "**A** [accepted] (untitled)" in summary.read_text(encoding="utf-8")


def test_skip_evidence_still_checks_ledger(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    verdicts = {"verdicts": [_v("rejected", issue_id="A", title="t")]}
    argv = _ledger_cli(tmp_path, verdicts, [{"id": "A"}, {"id": "B"}], "{}")
    del argv[argv.index("--plan") : argv.index("--plan") + 2]
    assert main([*argv, "--skip-evidence"]) == 0
    out = _out(capsys)
    assert out["unsupported_rejections"] is None
    assert out["verdict_detail"] == []
    assert out["missing_verdicts"] == [{"id": "B", "title": "(untitled)"}]
