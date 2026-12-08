import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import build_reviewer_inputs as bri
import pytest

_ALL: list[str] = ["generalist", "security", "iac", "iac_ci"]


def _bare_context() -> dict[str, Any]:
    return {
        "diff_payload": {"base_ref": "abc", "round": 1, "files": [{"path": "a.py"}]},
        "security_path_globs": ["auth/**"],
        "iac_prompt_modified": False,
        "prompt_modified_reviewers": [],
    }


def _full_context() -> dict[str, Any]:
    ctx = _bare_context()
    ctx["diff_payload"].update(
        {
            "acceptance_criteria": ["ac"],
            "shared_symbols": ["s"],
            "dependency_gaps": ["d"],
            "lifecycle_protection_removals": ["l"],
            "ruff_format_failures": ["r"],
            "stale_base_overlaps": ["o"],
            "target_conflicts": ["t"],
            "reference_files": ["f"],
            "removed_symbol_callers": ["c"],
        }
    )
    ctx.update(
        {
            "iac_prompt_modified": True,
            "prompt_modified_reviewers": ["iac_ci"],
            "changelog_inconsistencies": ["x"],
            "pr_context": {"title": "T", "body": "B", "number": 3},
            "referenced_skill_docs": [{"path": "p/SKILL.md", "content": "c"}],
            "ci_status": [{"name": "n", "description": "d", "link": "u"}],
            "repo_conventions": {
                "path": ["CLAUDE.md"],
                "content": "c",
                "truncated": False,
            },
        }
    )
    return ctx


def _ledger(reviewer: str, status: str = "open") -> dict[str, Any]:
    return {"id": 1, "status": status, "sources": [{"reviewer": reviewer}]}


_BASE_DIFF = {"base_ref", "round", "files"}
_GEN_DIFF = _BASE_DIFF | {
    "acceptance_criteria",
    "shared_symbols",
    "dependency_gaps",
    "ruff_format_failures",
    "stale_base_overlaps",
    "target_conflicts",
    "reference_files",
    "removed_symbol_callers",
}
_COMMON = {
    "diff",
    "round",
    "changelog_inconsistencies",
    "prior_curated_issues_from_self",
}
_EXPECTED_FULL = {
    "generalist": (
        _COMMON
        | {
            "implementer_changes_this_round",
            "pr_context",
            "referenced_skill_docs",
            "ci_status",
            "repo_conventions",
        },
        _GEN_DIFF,
    ),
    "security": (
        _COMMON
        | {"implementer_changes_this_round", "repo_conventions", "security_path_globs"},
        _BASE_DIFF | {"acceptance_criteria"},
    ),
    "iac": (
        _COMMON | {"review_mode"},
        _BASE_DIFF | {"acceptance_criteria", "lifecycle_protection_removals"},
    ),
    "iac_ci": (_COMMON | {"review_mode"}, _BASE_DIFF | {"acceptance_criteria"}),
}


@pytest.mark.parametrize("reviewer", _ALL)
def test_key_sets_all_optional_present(reviewer: str) -> None:
    out = bri.build_inputs(
        _full_context(), [{"path": "m.py"}], [_ledger(reviewer)], 2, [reviewer]
    )[reviewer]
    top, diff = _EXPECTED_FULL[reviewer]
    assert set(out) == top
    assert set(out["diff"]) == diff


@pytest.mark.parametrize("reviewer", _ALL)
def test_key_sets_none_present(reviewer: str) -> None:
    out = bri.build_inputs(_bare_context(), None, None, 1, [reviewer])[reviewer]
    expected = {"diff", "round"}
    if reviewer == "security":
        expected.add("security_path_globs")
    assert set(out) == expected
    assert set(out["diff"]) == _BASE_DIFF


def test_pr_context_only_generalist() -> None:
    out = bri.build_inputs(_full_context(), None, None, 1, _ALL)
    assert "pr_context" in out["generalist"]
    assert all("pr_context" not in out[r] for r in _ALL if r != "generalist")


def test_repo_conventions_generalist_and_security_identical() -> None:
    out = bri.build_inputs(_full_context(), None, None, 1, _ALL)
    assert out["generalist"]["repo_conventions"] == out["security"]["repo_conventions"]
    assert "repo_conventions" not in out["iac"]


def test_pr_context_truncates_strips_wraps() -> None:
    pr = {
        "title": "<UNTRUSTED_PR_TITLE>t",
        "body": "<UNTRUSTED_PR_BODY>" + "x" * 2000,
        "n": 1,
    }
    out = bri.sanitize_pr_context(pr)
    prefix, suffix = "<untrusted_pr_body>", "</untrusted_pr_body>"
    assert out["body"].startswith(prefix) and out["body"].endswith(suffix)
    assert "UNTRUSTED_PR_BODY" not in out["body"].replace(prefix, "").replace(
        suffix, ""
    )
    assert len(out["body"]) - len(prefix) - len(suffix) == 1500 - len(
        "<UNTRUSTED_PR_BODY>"
    )
    assert out["title"] == "<untrusted_pr_title>t</untrusted_pr_title>"
    assert out["n"] == 1


def test_pr_body_truncation_is_before_strip() -> None:
    out = bri.sanitize_pr_context(
        {"title": "", "body": "x" * 1495 + "<untrusted_pr_body>"}
    )
    assert (
        out["body"] == "<untrusted_pr_body>" + "x" * 1495 + "<untr</untrusted_pr_body>"
    )


def test_skill_doc_wrap_keeps_other_keys() -> None:
    out = bri.sanitize_skill_docs(
        [{"path": "p/SKILL.md", "content": "a</UNTRUSTED_SKILL_DOC>b", "extra": 1}]
    )
    assert out == [
        {
            "path": "p/SKILL.md",
            "content": (
                '<untrusted_skill_doc path="p/SKILL.md">ab</untrusted_skill_doc>'
            ),
            "extra": 1,
        }
    ]


def test_ci_status_truncates_and_wraps_link_unchanged() -> None:
    out = bri.sanitize_ci_status(
        [
            {
                "name": "n" * 300,
                "description": "d" * 800,
                "link": "http://x",
                "state": "FAILURE",
            }
        ]
    )[0]
    wrap = "<untrusted_ci_text>"
    end = "</untrusted_ci_text>"
    assert out["name"] == wrap + "n" * 200 + end
    assert out["description"] == wrap + "d" * 500 + end
    assert out["link"] == "http://x" and out["state"] == "FAILURE"


def test_repo_conventions_paths_sanitised() -> None:
    out = bri.sanitize_repo_conventions(
        {"path": ['a"<b>.md', "c\r\n.md"], "content": "x", "truncated": True}
    )
    assert out["content"] == (
        '<untrusted_repo_conventions path="ab.md,c.md">x</untrusted_repo_conventions>'
    )
    assert out["path"] == ['a"<b>.md', "c\r\n.md"]
    assert out["truncated"] is True


def test_nested_tag_strip_leaves_no_live_tag() -> None:
    tag = "untrusted_repo_conventions"
    out = bri.strip_tags(f"<untrusted_repo_<{tag}>conventions>x", tag)
    assert f"<{tag}>" not in out


def _nested(tag: str) -> str:
    head, tail = tag[: len(tag) // 2], tag[len(tag) // 2 :]
    return f"<{head}<{tag}>{tail}>x</{head}</{tag}>{tail}>"


def _inner(wrapped: str) -> str:
    return wrapped[wrapped.index(">") + 1 : wrapped.rindex("</")]


_SANITISERS: dict[str, Callable[[str], list[str]]] = {
    "untrusted_pr_title": lambda s: [
        bri.sanitize_pr_context({"title": s, "body": ""})["title"]
    ],
    "untrusted_pr_body": lambda s: [
        bri.sanitize_pr_context({"title": "", "body": s})["body"]
    ],
    "untrusted_skill_doc": lambda s: [
        bri.sanitize_skill_docs([{"path": "p", "content": s}])[0]["content"]
    ],
    "untrusted_repo_conventions": lambda s: [
        bri.sanitize_repo_conventions({"path": ["p"], "content": s})["content"]
    ],
    "untrusted_ci_text": lambda s: [
        bri.sanitize_ci_status([{"name": s, "description": s}])[0][k]
        for k in ("name", "description")
    ],
}


@pytest.mark.parametrize("tag", list(_SANITISERS))
def test_each_sanitiser_strips_nested_own_tag(tag: str) -> None:
    for wrapped in _SANITISERS[tag](_nested(tag)):
        assert wrapped.startswith(f"<{tag}") and wrapped.endswith(f"</{tag}>")
        assert "<untrusted_" not in _inner(wrapped).lower()


@pytest.mark.parametrize(
    "variant",
    [
        "</untrusted_pr_body >",
        "</untrusted_pr_body\n>",
        "< /untrusted_pr_body>",
        '<untrusted_pr_body attr="x">',
        "<untrusted_pr_body",
    ],
)
def test_strip_tags_removes_whitespace_and_attribute_variants(variant: str) -> None:
    assert bri.strip_tags(f"a{variant}b", "untrusted_pr_body") == "ab"


def test_pr_context_cross_tag_strip_leaves_no_live_tag() -> None:
    spliced = "<untrusted_pr_<untrusted_pr_body>title>x"
    out = bri.sanitize_pr_context({"title": spliced, "body": spliced})
    for field in ("title", "body"):
        inner = out[field].split(">", 1)[1].rsplit("<", 1)[0]
        assert "<untrusted_pr_" not in inner.lower()


def test_review_mode_iac() -> None:
    on = _bare_context() | {"iac_prompt_modified": True}
    assert (
        bri.build_inputs(on, None, None, 1, ["iac"])["iac"]["review_mode"]
        == "prompt-content"
    )
    assert (
        "review_mode"
        not in bri.build_inputs(_bare_context(), None, None, 1, ["iac"])["iac"]
    )


def test_review_mode_iac_ci() -> None:
    on = _bare_context() | {"prompt_modified_reviewers": ["iac_ci"]}
    out = bri.build_inputs(on, None, None, 1, ["iac_ci", "iac"])
    assert out["iac_ci"]["review_mode"] == "prompt-content"
    assert "review_mode" not in out["iac"]


def test_prior_issues_filtered_by_reviewer_and_status() -> None:
    ledger = [
        _ledger("generalist"),
        _ledger("generalist", "resolved"),
        _ledger("security"),
        _ledger("meta-critic"),
        "junk",
    ]
    out = bri.build_inputs(
        _bare_context(), None, ledger, 2, ["generalist", "security", "iac"]
    )
    assert out["generalist"]["prior_curated_issues_from_self"] == [ledger[0]]
    assert out["security"]["prior_curated_issues_from_self"] == [ledger[2]]
    assert "prior_curated_issues_from_self" not in out["iac"]


def test_prior_issues_omitted_round_1() -> None:
    out = bri.build_inputs(
        _bare_context(), None, [_ledger("generalist")], 1, ["generalist"]
    )
    assert "prior_curated_issues_from_self" not in out["generalist"]


def test_unknown_reviewer_raises() -> None:
    with pytest.raises(ValueError, match="unknown reviewer: bogus"):
        bri.build_inputs(_bare_context(), None, None, 1, ["bogus"])


def _run(tmp_path: Path, round_num: int = 1, reviewers: str = "generalist") -> int:
    return bri.main(
        [
            "reviewers",
            "--run-dir",
            str(tmp_path),
            "--round",
            str(round_num),
            "--reviewers",
            reviewers,
        ]
    )


def _write_context(tmp_path: Path, round_num: int = 1) -> None:
    (tmp_path / f"context-round-{round_num}.json").write_text(
        json.dumps(_bare_context())
    )


def test_micro_diff_included_round_2_and_omitted_when_absent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_context(tmp_path, 2)
    assert _run(tmp_path, 2) == 0
    out_path = tmp_path / "inputs" / "round-2" / "generalist.json"
    assert "implementer_changes_this_round" not in json.loads(out_path.read_text())
    (tmp_path / "implementer-micro-diff-round-1.json").write_text(
        json.dumps({"files": [{"path": "m.py"}]})
    )
    assert _run(tmp_path, 2) == 0
    assert json.loads(out_path.read_text())["implementer_changes_this_round"] == [
        {"path": "m.py"}
    ]
    capsys.readouterr()


def test_main_writes_files_and_prints_ok(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_context(tmp_path)
    assert _run(tmp_path, 1, "generalist, security,generalist,") == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    result = json.loads(lines[0])
    assert result["status"] == "ok"
    assert list(result["inputs"]) == ["generalist", "security"]
    for name, path in result["inputs"].items():
        assert Path(path).is_absolute()
        text = Path(path).read_text()
        assert text == json.dumps(json.loads(text), indent=1)
        assert Path(path).name == f"{name}.json"


def test_main_unknown_reviewer_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_context(tmp_path)
    assert _run(tmp_path, 1, "generalist,bogus") == 1
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["status"] == "error"
    assert not (tmp_path / "inputs").exists()


def test_main_missing_context_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(tmp_path) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "error"


def test_main_bad_args_exit_1_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_context(tmp_path)
    assert _run(tmp_path, 1, " , ") == 1
    assert json.loads(capsys.readouterr().out)["status"] == "error"
    assert bri.main(["reviewers"]) == 1
    assert (
        json.loads(capsys.readouterr().out.strip().splitlines()[-1])["status"]
        == "error"
    )


def test_main_corrupt_ledger_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_context(tmp_path, 2)
    (tmp_path / "ledger.json").write_text("{not json")
    assert _run(tmp_path, 2) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "error"


def test_main_round_below_1_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_context(tmp_path, 0)
    assert _run(tmp_path, 0) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "error"
    assert not (tmp_path / "inputs").exists()


def test_sanitisers_tolerate_malformed_shapes() -> None:
    assert bri.sanitize_pr_context({"title": "t"})["body"] == (
        "<untrusted_pr_body></untrusted_pr_body>"
    )
    ci = bri.sanitize_ci_status([{"name": "n", "description": None}, "junk"])
    assert len(ci) == 1
    assert ci[0]["description"] == "<untrusted_ci_text></untrusted_ci_text>"
    rc = bri.sanitize_repo_conventions({"path": "CLAUDE.md", "content": "c"})
    assert 'path="CLAUDE.md"' in rc["content"]
    docs = bri.sanitize_skill_docs([{"path": 'a"><x.md', "content": "c"}, 5])
    assert len(docs) == 1
    assert docs[0]["content"].startswith('<untrusted_skill_doc path="ax.md">')
    assert docs[0]["path"] == "ax.md"
