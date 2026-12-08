import json
from pathlib import Path
from typing import Any

import build_reviewer_inputs as bri
import pytest

PROMPT = "adversarial-review/agents/reviewer-architecture.md"
NOTE = (
    "Note: scope map filter matched zero files in this diff. Reviewing full diff "
    "against architecture docs as a best-effort pass."
)


def _write_ctx(tmp_path: Path, files: list[Any], **over: Any) -> None:
    ctx: dict[str, Any] = {
        "diff_payload": {"base_ref": "b", "round": 1, "files": files},
        "architecture_scope_map": ["src/*"],
        "architecture_docs": [],
        "prompt_modified_reviewers": [],
    }
    ctx.update(over)
    (tmp_path / "context-round-1.json").write_text(json.dumps(ctx))


def _run_arch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> tuple[dict[str, Any], dict[str, Any]]:
    argv = ["reviewers", "--run-dir", str(tmp_path), "--round", "1"]
    assert bri.main([*argv, "--reviewers", "architecture"]) == 0
    res = json.loads(capsys.readouterr().out)
    inp = json.loads(Path(res["inputs"]["architecture"]).read_text())
    return res, inp


def test_architecture_normal_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Criterion: architecture tests for normal path (filtered files, no
    `notes`, flag true)."""
    _write_ctx(tmp_path, [{"path": "src/a.py"}, {"path": "docs/x.md"}])
    res, inp = _run_arch(tmp_path, capsys)
    assert inp["diff"]["files"] == [{"path": "src/a.py"}]
    assert "notes" not in inp
    assert res["architecture_scope_genuinely_matched"] is True


def test_architecture_fallback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Criterion: architecture tests for fallback (all files, exact `notes`
    string, flag false)."""
    files = [{"path": "docs/x.md"}, {"path": "docs/y.md"}]
    _write_ctx(tmp_path, files)
    res, inp = _run_arch(tmp_path, capsys)
    assert inp["diff"]["files"] == files
    assert inp["notes"] == NOTE
    assert res["architecture_scope_genuinely_matched"] is False


def test_architecture_prompt_union_zero_other_matches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Criterion: prompt-content union with zero other matches (flag false,
    `review_mode` set, `notes` set)."""
    files = [{"path": "docs/x.md"}, {"path": PROMPT}]
    _write_ctx(tmp_path, files, prompt_modified_reviewers=["architecture"])
    res, inp = _run_arch(tmp_path, capsys)
    assert res["architecture_scope_genuinely_matched"] is False
    assert inp["review_mode"] == "prompt-content"
    assert inp["notes"] == NOTE
    assert {"path": PROMPT} in inp["diff"]["files"]


def test_architecture_prompt_union_added_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Criterion: union when other files matched (prompt file added once)."""
    files = [{"path": "src/a.py"}, {"path": "docs/x.md"}, {"path": PROMPT}]
    _write_ctx(tmp_path, files, prompt_modified_reviewers=["architecture"])
    res, inp = _run_arch(tmp_path, capsys)
    assert inp["diff"]["files"] == [{"path": "src/a.py"}, {"path": PROMPT}]
    assert res["architecture_scope_genuinely_matched"] is True

    _write_ctx(
        tmp_path,
        files,
        prompt_modified_reviewers=["architecture"],
        architecture_scope_map=["adversarial-review/*/*"],
    )
    _, inp = _run_arch(tmp_path, capsys)
    assert inp["diff"]["files"] == [{"path": PROMPT}]


def test_architecture_micro_diff_filtered_and_omitted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Criterion: micro-diff filtered and omitted when empty."""
    _write_ctx(tmp_path, [{"path": "src/a.py"}])
    (tmp_path / "implementer-micro-diff-round-1.json").write_text(
        json.dumps({"files": [{"path": "src/a.py"}, {"path": "docs/x.md"}]})
    )
    argv = ["reviewers", "--run-dir", str(tmp_path), "--round", "2"]
    ctx = json.loads((tmp_path / "context-round-1.json").read_text())
    (tmp_path / "context-round-2.json").write_text(json.dumps(ctx))
    assert bri.main([*argv, "--reviewers", "architecture"]) == 0
    res = json.loads(capsys.readouterr().out)
    inp = json.loads(Path(res["inputs"]["architecture"]).read_text())
    assert inp["implementer_changes_this_round"] == [{"path": "src/a.py"}]

    (tmp_path / "implementer-micro-diff-round-1.json").write_text(
        json.dumps({"files": [{"path": "docs/x.md"}]})
    )
    assert bri.main([*argv, "--reviewers", "architecture"]) == 0
    res = json.loads(capsys.readouterr().out)
    inp = json.loads(Path(res["inputs"]["architecture"]).read_text())
    assert "implementer_changes_this_round" not in inp


def test_architecture_empty_docs_kept(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Criterion: `architecture_docs: []` kept."""
    _write_ctx(tmp_path, [{"path": "src/a.py"}])
    _, inp = _run_arch(tmp_path, capsys)
    assert inp["architecture_docs"] == []


def _meta_dir(
    tmp_path: Path,
    inputs: dict[str, Any],
    outputs: dict[str, str],
    **ctx: Any,
) -> dict[str, Any]:
    context: dict[str, Any] = {"diff_payload": {"base_ref": "b", "files": []}}
    context.update(ctx)
    (tmp_path / "context-round-1.json").write_text(json.dumps(context))
    (tmp_path / "inputs" / "round-1").mkdir(parents=True)
    (tmp_path / "outputs" / "round-1").mkdir(parents=True)
    for name, obj in inputs.items():
        (tmp_path / "inputs" / "round-1" / f"{name}.json").write_text(json.dumps(obj))
    for name, raw in outputs.items():
        (tmp_path / "outputs" / "round-1" / f"{name}.json").write_text(raw)
    return context


def _meta(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], *extra: str
) -> dict[str, Any]:
    argv = ["meta-critic", "--run-dir", str(tmp_path), "--round", "1", *extra]
    assert bri.main(argv) == 0
    return json.loads(capsys.readouterr().out)


def _out(**extra: Any) -> str:
    return json.dumps({"reviewer": "generalist", "issues": [], **extra})


def test_meta_critic_six_classifications(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Criterion: meta-critic tests for each of the six classifications."""
    dangling = {
        "issue_id": "AR-1",
        "disposition": "superseded",
        "replacement_source_issue_id": "G-9",
    }
    names = ["empty", "gone", "notjson", "badshape", "fm7b", "fm7a", "fine"]
    inputs: dict[str, Any] = {n: {} for n in names}
    inputs["fm7a"] = {"prior_curated_issues_from_self": [{"id": "AR-1"}]}
    outputs = {
        "empty": "",
        "notjson": "nope",
        "badshape": '{"reviewer":"generalist","issues":"x"}',
        "fm7b": _out(prior_issue_actions=[dangling]),
        "fm7a": _out(),
        "fine": _out(),
    }
    _meta_dir(tmp_path, inputs, outputs)
    got = {n: v["status"] for n, v in _meta(tmp_path, capsys)["reviewers"].items()}
    assert got == {
        "empty": "missing-output",
        "gone": "missing-output",
        "notjson": "malformed-json",
        "badshape": "malformed-json",
        "fm7b": "missing-prior-issue-actions",
        "fm7a": "missing-prior-issue-actions",
        "fine": "ok",
    }


def test_meta_critic_injects_empty_prior_issue_actions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Criterion: meta-critic test for `prior_issue_actions: []` injection."""
    _meta_dir(tmp_path, {"generalist": {}}, {"generalist": _out()})
    res = _meta(tmp_path, capsys)
    written = json.loads(Path(res["meta_critic_input"]).read_text())
    assert written["reviewer_outputs"][0]["prior_issue_actions"] == []


def test_meta_critic_passes_through_skipped_and_prompt_defense(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Criterion: meta-critic tests for `skipped_reviewers` and
    `prompt_defense_missing` pass-through."""
    _meta_dir(
        tmp_path,
        {"generalist": {}},
        {"generalist": _out()},
        prompt_defense_missing=["security"],
    )
    res = _meta(tmp_path, capsys, "--skipped", "iac,iac_ci")
    written = json.loads(Path(res["meta_critic_input"]).read_text())
    assert written["skipped_reviewers"] == ["iac", "iac_ci"]
    assert written["prompt_defense_missing"] == ["security"]


def test_build_reviewer_inputs_calls_validate_reviewer_issue() -> None:
    """Criterion: `grep -n 'validate_reviewer_issue'
    adversarial-review/scripts/build_reviewer_inputs.py` prints a line."""
    src = Path(bri.__file__).read_text()
    assert "validate_reviewer_issue" in src
