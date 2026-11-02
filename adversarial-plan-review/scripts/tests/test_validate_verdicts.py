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


def test_justification_truncated(tmp_path: Path) -> None:
    out = _run([_v("rejected", _pq("alpha"), justification="x" * 500)], tmp_path)
    assert len(out["verdict_detail"][0]["justification"]) == 300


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
