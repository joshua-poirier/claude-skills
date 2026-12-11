import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

import build_reviewer_inputs as bri
import pytest

PROMPT = "adversarial-review/agents/reviewer-architecture.md"
A = {"path": "src/core/a.py"}
X = {"path": "docs/x.md"}
P = {"path": PROMPT}


def _ctx(**over: Any) -> dict[str, Any]:
    ctx: dict[str, Any] = {
        "diff_payload": {"base_ref": "b", "round": 1, "files": [A, X, P]},
        "architecture_scope_map": ["src/core/*"],
        "architecture_docs": [{"path": "docs/architecture/o.md", "content": "c"}],
        "prompt_modified_reviewers": [],
    }
    ctx.update(over)
    return ctx


def _arch(ctx: dict[str, Any], micro: list[Any] | None = None) -> dict[str, Any]:
    return bri.build_inputs(ctx, micro, None, 1, ["architecture"])["architecture"]


def test_arch_normal_path() -> None:
    out = _arch(_ctx())
    assert out["diff"]["files"] == [A]
    assert "notes" not in out and "notes" not in out["diff"]
    assert bri.architecture_scope_genuinely_matched(_ctx()) is True


def test_arch_fallback() -> None:
    ctx = _ctx(architecture_scope_map=["nomatch/*"])
    out = _arch(ctx)
    assert out["diff"]["files"] == [A, X, P]
    assert out["notes"] == bri.ARCH_FALLBACK_NOTE
    assert bri.architecture_scope_genuinely_matched(ctx) is False


def test_arch_missing_scope_map_falls_back() -> None:
    ctx = _ctx()
    del ctx["architecture_scope_map"]
    assert _arch(ctx)["notes"] == bri.ARCH_FALLBACK_NOTE


def test_arch_prompt_union_zero_matches() -> None:
    ctx = _ctx(
        architecture_scope_map=["nomatch/*"], prompt_modified_reviewers=["architecture"]
    )
    out = _arch(ctx)
    assert bri.architecture_scope_genuinely_matched(ctx) is False
    assert out["review_mode"] == "prompt-content"
    assert out["notes"] == bri.ARCH_FALLBACK_NOTE


def test_arch_prompt_union_with_matches() -> None:
    out = _arch(_ctx(prompt_modified_reviewers=["architecture"]))
    assert out["diff"]["files"] == [A, P]
    assert out["review_mode"] == "prompt-content"


def test_arch_prompt_union_not_duplicated_when_in_scope() -> None:
    ctx = _ctx(
        architecture_scope_map=["adversarial-review/*/*"],
        prompt_modified_reviewers=["architecture"],
    )
    assert _arch(ctx)["diff"]["files"] == [P]


def test_arch_prompt_union_via_renamed_from() -> None:
    renamed = {"path": "new/name.md", "renamed_from": PROMPT}
    ctx = _ctx(prompt_modified_reviewers=["architecture"])
    ctx["diff_payload"]["files"] = [A, X, renamed]
    assert _arch(ctx)["diff"]["files"] == [A, renamed]


def test_arch_prompt_modified_but_absent_from_diff() -> None:
    ctx = _ctx(prompt_modified_reviewers=["architecture"])
    ctx["diff_payload"]["files"] = [A, X]
    out = _arch(ctx)
    assert out["diff"]["files"] == [A]
    assert out["review_mode"] == "prompt-content"


def test_arch_micro_diff_filtered_and_omitted() -> None:
    assert _arch(_ctx(), [A, X])["implementer_changes_this_round"] == [A]
    assert "implementer_changes_this_round" not in _arch(_ctx(), [X])
    assert "implementer_changes_this_round" not in _arch(_ctx(), None)


def test_arch_docs_empty_kept() -> None:
    out = _arch(_ctx(architecture_docs=[]))
    assert out["architecture_docs"] == []


def test_main_arch_prints_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "context-round-1.json").write_text(json.dumps(_ctx()))
    rc = bri.main(
        [
            "reviewers",
            "--run-dir",
            str(tmp_path),
            "--round",
            "1",
            "--reviewers",
            "architecture",
        ]
    )
    res = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert res["architecture_scope_genuinely_matched"] is True


def _setup(
    tmp_path: Path, inputs: dict[str, Any], outputs: dict[str, str], **ctx: Any
) -> None:
    (tmp_path / "context-round-1.json").write_text(json.dumps(_ctx(**ctx)))
    (tmp_path / "inputs" / "round-1").mkdir(parents=True)
    (tmp_path / "outputs" / "round-1").mkdir(parents=True)
    for name, obj in inputs.items():
        (tmp_path / "inputs" / "round-1" / f"{name}.json").write_text(json.dumps(obj))
    for name, raw in outputs.items():
        (tmp_path / "outputs" / "round-1" / f"{name}.json").write_text(raw)


def _meta(tmp_path: Path, *extra: str) -> tuple[int, dict[str, Any]]:

    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = bri.main(
            ["meta-critic", "--run-dir", str(tmp_path), "--round", "1", *extra]
        )
    return rc, json.loads(buf.getvalue())


def _issue(sid: str = "G-1") -> dict[str, Any]:
    return {
        "source_issue_id": sid,
        "severity": "low",
        "category": "correctness",
        "file": "a.py",
        "line": 1,
        "description": "d",
        "suggested_fix": "f",
        "confidence": "high",
    }


def _ok(**extra: Any) -> str:
    return json.dumps({"reviewer": "generalist", "issues": [], **extra})


def _status(tmp_path: Path, name: str = "generalist") -> dict[str, str]:
    return _meta(tmp_path)[1]["reviewers"][name]


def test_meta_missing_output(tmp_path: Path) -> None:
    _setup(tmp_path, {"generalist": {}, "security": {}}, {"security": "  \n"})
    res = _meta(tmp_path)[1]["reviewers"]
    assert res["generalist"]["status"] == "missing-output"
    assert res["security"]["status"] == "missing-output"


def test_meta_malformed(tmp_path: Path) -> None:
    _setup(
        tmp_path,
        {"generalist": {}, "security": {}},
        {
            "generalist": "not json",
            "security": '{"reviewer":"generalist","issues":"x"}',
        },
    )
    res = _meta(tmp_path)[1]["reviewers"]
    assert res["generalist"]["status"] == "malformed-json"
    assert res["generalist"]["error"]
    assert res["security"]["status"] == "malformed-json"


def test_meta_fm7_b(tmp_path: Path) -> None:
    out = {
        "reviewer": "generalist",
        "issues": [_issue("G-1")],
        "prior_issue_actions": [
            {
                "issue_id": "AR-1",
                "disposition": "superseded",
                "replacement_source_issue_id": "G-9",
            }
        ],
    }
    _setup(tmp_path, {"generalist": {}}, {"generalist": json.dumps(out)})
    assert _status(tmp_path)["status"] == "missing-prior-issue-actions"


@pytest.mark.parametrize(
    ("issues", "replacement"),
    [([{"source_issue_id": ["x"]}], "G-1"), ([_issue("G-1")], {"x": 1})],
)
def test_meta_unhashable_ids_do_not_crash(
    tmp_path: Path, issues: list[Any], replacement: Any
) -> None:
    out = {
        "reviewer": "generalist",
        "issues": issues,
        "prior_issue_actions": [
            {
                "issue_id": "AR-1",
                "disposition": "superseded",
                "replacement_source_issue_id": replacement,
            }
        ],
    }
    _setup(tmp_path, {"generalist": {}}, {"generalist": json.dumps(out)})
    rc, res = _meta(tmp_path)
    assert rc == 0
    assert res["reviewers"]["generalist"]["status"] != "ok"


def test_meta_fm7_a(tmp_path: Path) -> None:
    inp = {"prior_curated_issues_from_self": [{"id": "AR-1"}, "junk"]}
    _setup(tmp_path, {"generalist": inp}, {"generalist": _ok()})
    assert _status(tmp_path)["status"] == "missing-prior-issue-actions"


def test_meta_ok_and_injects_actions(tmp_path: Path) -> None:
    _setup(tmp_path, {"generalist": {}}, {"generalist": _ok()})
    rc, res = _meta(tmp_path)
    assert rc == 0
    assert res["reviewers"]["generalist"] == {"status": "ok"}
    written = json.loads(Path(res["meta_critic_input"]).read_text())
    assert written["reviewer_outputs"][0]["prior_issue_actions"] == []


def test_meta_passthrough(tmp_path: Path) -> None:
    _setup(
        tmp_path,
        {"generalist": {}, "meta-critic": {"stale": True}},
        {"generalist": _ok()},
        prompt_defense_missing=["security"],
    )
    rc, res = _meta(tmp_path, "--skipped", "iac, iac_ci,")
    assert rc == 0
    assert list(res["reviewers"]) == ["generalist"]
    written = json.loads(Path(res["meta_critic_input"]).read_text())
    assert written["skipped_reviewers"] == ["iac", "iac_ci"]
    assert written["prompt_defense_missing"] == ["security"]
    assert written["round"] == 1
    assert written["diff"] == _ctx()["diff_payload"]


def test_meta_rerun_after_repair(tmp_path: Path) -> None:
    _setup(tmp_path, {"generalist": {}}, {"generalist": "oops"})
    assert _status(tmp_path)["status"] == "malformed-json"
    (tmp_path / "outputs" / "round-1" / "generalist.json").write_text(_ok())
    res = _meta(tmp_path)[1]
    assert res["reviewers"]["generalist"]["status"] == "ok"
    written = json.loads(Path(res["meta_critic_input"]).read_text())
    assert len(written["reviewer_outputs"]) == 1


def test_meta_non_object_outputs(tmp_path: Path) -> None:
    names = {"a": "null", "b": "[]", "c": '"x"', "d": _ok()}
    _setup(tmp_path, {n: {} for n in names}, names)
    res = _meta(tmp_path)[1]["reviewers"]
    assert [res[n]["status"] for n in "abc"] == ["malformed-json"] * 3
    assert res["d"]["status"] == "ok"


@pytest.mark.parametrize("opener", ["```json", "```", "  ```JSON  "])
def test_meta_fenced_output_matches_unfenced(tmp_path: Path, opener: str) -> None:
    _setup(tmp_path, {"generalist": {}}, {"generalist": f"{opener}\n{_ok()}\n```\n"})
    fenced = _meta(tmp_path)[1]["reviewers"]["generalist"]
    (tmp_path / "outputs" / "round-1" / "generalist.json").write_text(_ok())
    plain = _meta(tmp_path)[1]["reviewers"]["generalist"]
    assert fenced == plain == {"status": "ok"}


def _nine_issues() -> str:
    issue = {
        "severity": "low",
        "title": "t",
        "explanation": "e",
        "suggestion": "s",
        "location": {"file": "a.py", "side": "new", "start_line": 1, "end_line": 1},
    }
    return _ok(issues=[{**issue, "source_issue_id": f"G-{i}"} for i in range(1, 10)])


def _assert_nine_ok(tmp_path: Path, raw: str) -> None:
    _setup(tmp_path, {"generalist": {}}, {"generalist": raw})
    res = _meta(tmp_path)[1]
    assert res["reviewers"]["generalist"] == {"status": "ok"}
    written = json.loads(Path(res["meta_critic_input"]).read_text())
    assert len(written["reviewer_outputs"][0]["issues"]) == 9


def test_fenced_output_with_trailing_prose_is_ok(tmp_path: Path) -> None:
    _assert_nine_ok(tmp_path, f"```json\n{_nine_issues()}\n```\n\nI found nine issues.")


def test_braces_in_trailing_prose_are_ignored(tmp_path: Path) -> None:
    _assert_nine_ok(tmp_path, f"{_nine_issues()}\nSee {{config}}.")


def test_braces_before_the_payload_are_malformed(tmp_path: Path) -> None:
    raw = f"See {{config}}.\n{_nine_issues()}"
    _setup(tmp_path, {"generalist": {}}, {"generalist": raw})
    assert _status(tmp_path)["status"] == "malformed-json"


@pytest.mark.parametrize(
    "raw",
    [
        f"{_ok()}\n{_nine_issues()}",
        f"[{_ok()}, {_nine_issues()}]",
        f'{{"reviewer": "generalist", "issues": [], "extra": {_ok()}',
    ],
    ids=["empty-then-real", "array", "truncated-outer"],
)
def test_more_than_one_payload_is_malformed(tmp_path: Path, raw: str) -> None:
    _setup(tmp_path, {"generalist": {}}, {"generalist": raw})
    assert _status(tmp_path)["status"] == "malformed-json"


def test_meta_invalid_utf8_output(tmp_path: Path) -> None:
    _setup(tmp_path, {"generalist": {}}, {})
    (tmp_path / "outputs" / "round-1" / "generalist.json").write_bytes(b"\xff\xfe")
    assert _status(tmp_path)["status"] == "malformed-json"


def test_meta_errors(tmp_path: Path) -> None:
    rc, res = _meta(tmp_path)
    assert (rc, res["status"]) == (1, "error")
    (tmp_path / "context-round-1.json").write_text(json.dumps(_ctx()))
    rc, res = _meta(tmp_path)
    assert (rc, res["status"]) == (1, "error")
    (tmp_path / "inputs" / "round-1").mkdir(parents=True)
    (tmp_path / "inputs" / "round-1" / "generalist.json").write_text("{bad")
    assert _meta(tmp_path)[0] == 1

    with redirect_stdout(io.StringIO()):
        assert (
            bri.main(["meta-critic", "--run-dir", str(tmp_path), "--round", "0"]) == 1
        )


def test_repair_prompt_points_at_full_prior_output(tmp_path: Path) -> None:
    raw = "FINDING-MARKER\r\n" * 400
    _setup(tmp_path, {"generalist": {}}, {})
    out = tmp_path / "outputs" / "round-1" / "generalist.json"
    out.write_bytes(raw.encode())
    prompt = _status(tmp_path)["repair_prompt"]
    saved = out.with_name("generalist.attempt-1.txt").resolve()
    assert saved.read_bytes() == raw.encode()
    assert str(saved) in prompt
    assert "FINDING-MARKER" not in prompt
    assert "untrusted" in prompt.lower()


def test_repair_prompt_keeps_first_attempt(tmp_path: Path) -> None:
    _setup(tmp_path, {"generalist": {}}, {"generalist": "first"})
    _meta(tmp_path)
    out = tmp_path / "outputs" / "round-1" / "generalist.json"
    out.write_text("second")
    assert "repair_prompt" in _status(tmp_path)
    assert out.with_name("generalist.attempt-1.txt").read_text() == "first"
