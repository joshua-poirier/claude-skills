import hashlib
import json
from pathlib import Path
from typing import Any

import build_ledger
import pytest

FIVE = ["completeness", "feasibility", "alternatives", "scope", "risk"]
LEDGER_KEYS = {
    "id", "canonical_key", "root_cause_category", "severity", "title",
    "explanation", "suggestion", "location", "sources", "status",
    "first_seen_round", "last_seen_round",
}  # fmt: skip


def issue(
    title: str, sev: str, reviewer: str = "risk", excerpt: str = "x", section: str = "S"
) -> dict[str, Any]:
    return {
        "root_cause_category": "cat",
        "severity": sev,
        "title": title,
        "explanation": f"why {title}",
        "suggestion": f"fix {title}",
        "location": {"section": section, "excerpt": excerpt},
        "sources": [{"reviewer": reviewer, "source_issue_id": "r1", "round": 1}],
    }


def go(
    tmp_path: Path,
    issues: list[dict[str, Any]],
    *extra: str,
    reviewers: list[str] = FIVE,
    mode: str = "apply",
    out: str = "out",
) -> int:
    meta = tmp_path / "meta.json"
    meta.write_text(json.dumps({"curated_issues": issues, "round_summary": "sum"}))
    run = tmp_path / "run.json"
    run.write_text(
        json.dumps(
            {"run_id": "R1", "plan_path": "p.md", "mode": mode, "reviewers": reviewers}
        )
    )
    args = ["--meta-critic", str(meta), "--run-json", str(run)]
    return build_ledger.main([*args, "--out-dir", str(tmp_path / out), *extra])


def load(tmp_path: Path, name: str, out: str = "out") -> Any:
    return json.loads((tmp_path / out / name).read_text())


def test_ids_follow_severity_then_meta_order(tmp_path: Path) -> None:
    items = [issue(t, s) for t, s in [("A", "low"), ("B", "high"), ("C", "low")]]
    assert go(tmp_path, [*items, issue("D", "critical")]) == 0
    got = [(r["id"], r["title"]) for r in load(tmp_path, "ledger.json")]
    assert got == [(f"APR-R1-00{n}", t) for n, t in enumerate("DBAC", 1)]


def test_identity_fields(tmp_path: Path) -> None:
    raw = hashlib.sha1(b"a b", usedforsecurity=False).hexdigest()
    key = hashlib.sha1(f"S|cat|{raw}".encode(), usedforsecurity=False).hexdigest()
    assert build_ledger.identity("S", "cat", "  a\n b  ") == (
        f"sha1:{raw}",
        f"sha1:{key}",
    )
    go(tmp_path, [issue("A", "low", excerpt="  a\n b  ")])
    rec = load(tmp_path, "ledger.json")[0]
    assert rec["location"]["excerpt_fingerprint"] == f"sha1:{raw}"
    assert rec["canonical_key"] == f"sha1:{key}"


def test_findings_shape(tmp_path: Path) -> None:
    go(tmp_path, [issue("A", "low")])
    f = load(tmp_path, "findings.json")[0]
    assert set(f) == {
        "id", "root_cause_category", "severity", "title",
        "explanation", "suggestion", "location",
    }  # fmt: skip
    assert set(f["location"]) == {"section", "excerpt"}
    rec = load(tmp_path, "ledger.json")[0]
    assert set(rec) == LEDGER_KEYS
    assert (rec["status"], rec["first_seen_round"], rec["last_seen_round"]) == (
        "open",
        1,
        1,
    )


def test_report_omits_empty_tiers_and_builds_rerun(tmp_path: Path) -> None:
    items = [issue("A", "high"), issue("B", "low")]
    args = ["--ticket", "7", "--raised", "triage=3"]
    go(tmp_path, items, *args, reviewers=["completeness", "risk", "feasibility"],
       mode="dry-run")  # fmt: skip
    lines = (tmp_path / "out" / "findings-report.md").read_text().splitlines()
    text = "\n".join(lines)
    assert "### Medium" not in text and "### High (1)" in text
    assert lines[-1] == (
        "Re-run: /adversarial-plan-review p.md --ticket 7 --dry-run --reviewers risk"
    )
    assert "- triage: 3 issues raised (orientation" in text
    assert "- feasibility: 0 issues raised → 0 curated" in text
    assert "- risk: 0 issues raised → 2 curated" in text
    go(tmp_path, items, out="all")
    last = (tmp_path / "all" / "findings-report.md").read_text().splitlines()[-1]
    assert last == "Re-run: /adversarial-plan-review p.md"
    go(tmp_path, [issue("C", "low", reviewer="scope")], reviewers=["risk"], out="none")
    last = (tmp_path / "none" / "findings-report.md").read_text().splitlines()[-1]
    assert last == "Re-run: /adversarial-plan-review p.md"


def test_empty_curated(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "findings-report.md").write_text("stale")
    assert go(tmp_path, []) == 0
    res = json.loads(capsys.readouterr().out)
    assert load(tmp_path, "ledger.json") == load(tmp_path, "findings.json") == []
    assert res["total"] == 0 and res["report"] is None
    assert not (tmp_path / "out" / "findings-report.md").exists()


def test_bad_meta_critic_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = tmp_path / "run.json"
    run.write_text(json.dumps({"run_id": "R", "plan_path": "p", "mode": "apply"}))
    bad = tmp_path / "bad.json"
    bad.write_text("nope")
    lst = tmp_path / "list.json"
    lst.write_text("[]")
    cases = {
        "missing": str(tmp_path / "nope.json"),
        "nonjson": str(bad),
        "list": str(lst),
    }
    metas: dict[str, dict[str, Any]] = {
        "dict": {"curated_issues": {}, "round_summary": ""},
        "sev": {"curated_issues": [issue("A", "urgent")], "round_summary": ""},
        "noloc": {
            "curated_issues": [{**issue("A", "low"), "location": None}],
            "round_summary": "",
        },
    }
    for name, content in metas.items():
        p = tmp_path / f"{name}.json"
        p.write_text(json.dumps(content))
        cases[name] = str(p)
    for path in cases.values():
        argv = ["--meta-critic", path, "--run-json", str(run)]
        assert build_ledger.main([*argv, "--out-dir", str(tmp_path / "o")]) == 2
    argv = ["--meta-critic", str(lst), "--run-json", str(run), "--raised", "x=y"]
    assert build_ledger.main([*argv, "--out-dir", str(tmp_path / "o")]) == 2
    assert capsys.readouterr().out == ""
    assert not (tmp_path / "o").exists()


def test_stdout_one_json_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = Path("a") / "b"
    assert go(tmp_path, [issue("A", "low")], out=str(out)) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    res = json.loads(lines[0])
    assert set(res) == {
        "total",
        "by_severity",
        "unknown_slugs",
        "ledger",
        "findings",
        "report",
    }
    assert set(res["by_severity"]) == set(build_ledger.TIERS)
    for k in ("ledger", "findings", "report"):
        assert Path(res[k]).is_absolute() and Path(res[k]).exists()


def test_report_exact_layout(tmp_path: Path) -> None:
    issues = [issue("A", "high"), issue("B", "high"), issue("C", "low")]
    assert go(tmp_path, issues, "--raised", "risk=4") == 0
    report = (tmp_path / "out" / "findings-report.md").read_text(encoding="utf-8")

    def block(n: int, t: str) -> str:
        return (
            f'**APR-R1-00{n}** | cat | S\n> "x"\n**{t}**\nwhy {t}\n'
            f"Suggestion: fix {t}\nSources: risk (r1)\n"
        )

    reviewers = "".join(
        f"- {r}: {4 if r == 'risk' else 0} issues raised → "
        f"{3 if r == 'risk' else 0} curated\n"
        for r in FIVE
    )
    assert report == (
        "## Adversarial Plan Review — Findings\nRun: R1 | Plan: p.md | Mode: apply\n"
        "3 issues found\n\n### High (2)\n"
        + block(1, "A")
        + "\n"
        + block(2, "B")
        + "\n### Low (1)\n"
        + block(3, "C")
        + "\n---\n### Per-Reviewer Breakdown\n"
        "- triage: 0 issues raised (orientation context only — not independently "
        "curated)\n" + reviewers + "\n### Round Summary\nsum\n\n---\n"
        "Re-run: /adversarial-plan-review p.md\n"
    )


VOCAB = (
    "| Value | Meaning |\n|---|---|\n"
    "| `risk-data-loss` | x |\n| `completeness-missing-step` | y |\n"
)


def vocab_file(tmp_path: Path, text: str = VOCAB) -> str:
    path = tmp_path / "vocab.md"
    path.write_text(text)
    return str(path)


def with_cat(item: dict[str, Any], cat: str) -> dict[str, Any]:
    return {**item, "root_cause_category": cat}


def test_unknown_slug_reported_not_dropped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    items = [
        with_cat(issue("A", "high"), "risk-data-loss"),
        with_cat(issue("B", "low"), "risk-made-up"),
    ]
    assert go(tmp_path, items, "--vocabulary", vocab_file(tmp_path)) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["unknown_slugs"] == [{"id": "APR-R1-002", "slug": "risk-made-up"}]
    assert len(load(tmp_path, "ledger.json")) == 2


def test_known_slugs_report_empty(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    items = [with_cat(issue("A", "low"), "completeness-missing-step")]
    assert go(tmp_path, items, "--vocabulary", vocab_file(tmp_path)) == 0
    assert json.loads(capsys.readouterr().out)["unknown_slugs"] == []
    assert go(tmp_path, items, out="plain") == 0
    assert json.loads(capsys.readouterr().out)["unknown_slugs"] == []


def test_missing_category_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert go(tmp_path, [with_cat(issue("A", "low"), "")], "--vocabulary",
              vocab_file(tmp_path)) == 0  # fmt: skip
    res = json.loads(capsys.readouterr().out)
    assert res["unknown_slugs"] == [{"id": "APR-R1-001", "slug": ""}]
    assert len(load(tmp_path, "ledger.json")) == 1


def test_unreadable_vocabulary_exits_2(tmp_path: Path) -> None:
    missing = str(tmp_path / "nope.md")
    assert go(tmp_path, [issue("A", "low")], "--vocabulary", missing) == 2


def test_empty_vocabulary_exits_2(tmp_path: Path) -> None:
    empty = vocab_file(tmp_path, "| Value | Meaning |\n|---|---|\n")
    assert go(tmp_path, [issue("A", "low")], "--vocabulary", empty) == 2


def test_real_vocabulary_parses() -> None:
    real = (
        Path(build_ledger.__file__).parent.parent / "references" / "reviewer-domains.md"
    )
    slugs = build_ledger.load_vocabulary(real)
    assert {
        "completeness-missing-step",
        "risk-data-loss",
        "risk-dependency-blocker",
    } <= slugs


def _run_json(tmp_path: Path, reviewers: object) -> Path:
    run = tmp_path / "run.json"
    run.write_text(
        json.dumps(
            {
                "run_id": "R1",
                "plan_path": "p.md",
                "mode": "apply",
                "reviewers": reviewers,
            }
        )
    )
    return run


def _meta(tmp_path: Path, issues: list[dict[str, Any]], fence: bool = False) -> Path:
    text = json.dumps({"curated_issues": issues, "round_summary": "sum"})
    meta = tmp_path / "meta.json"
    meta.write_text(f"```json\n{text}\n```\n" if fence else text)
    return meta


def _main(meta: Path, run: Path, tmp_path: Path, *extra: str) -> int:
    argv = ["--meta-critic", str(meta), "--run-json", str(run)]
    return build_ledger.main([*argv, "--out-dir", str(tmp_path / "out"), *extra])


def test_string_reviewers_is_one_element_list(tmp_path: Path) -> None:
    meta = _meta(tmp_path, [issue("A", "low", reviewer="scope")])
    assert _main(meta, _run_json(tmp_path, "scope"), tmp_path) == 0
    text = (tmp_path / "out" / "findings-report.md").read_text()
    assert "- scope: 0 issues raised → 1 curated\n" in text
    assert text.count("raised →") == 1
    assert text.splitlines()[-1].endswith("--reviewers scope")


@pytest.mark.parametrize("bad", [None, 3, {"a": 1}, ["ok", 1]])
def test_non_list_reviewers_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], bad: object
) -> None:
    meta = _meta(tmp_path, [issue("A", "low")])
    assert _main(meta, _run_json(tmp_path, bad), tmp_path) == 2
    assert "reviewers" in capsys.readouterr().err


def test_raised_is_trimmed(tmp_path: Path) -> None:
    assert go(tmp_path, [issue("A", "low")], "--raised", " risk = 3 ") == 0
    text = (tmp_path / "out" / "findings-report.md").read_text()
    assert "- risk: 3 issues raised → 1 curated\n" in text


@pytest.mark.parametrize("missing", [None, "absent", 7])
def test_non_string_section_never_renders_none(tmp_path: Path, missing: Any) -> None:
    item = issue("A", "low")
    if missing == "absent":
        del item["location"]["section"]
    else:
        item["location"]["section"] = missing
    assert go(tmp_path, [item]) == 0
    text = (tmp_path / "out" / "findings-report.md").read_text()
    assert "None" not in text
    assert "| cat | (none)\n" in text
    assert load(tmp_path, "ledger.json")[0]["location"]["section"] == ""


def test_fenced_meta_critic_is_stripped(tmp_path: Path) -> None:
    meta = _meta(tmp_path, [issue("A", "low")], fence=True)
    assert _main(meta, _run_json(tmp_path, FIVE), tmp_path) == 0
    assert len(load(tmp_path, "ledger.json")) == 1


def test_fenced_payload_null_section_and_string_reviewers(tmp_path: Path) -> None:
    item = issue("A", "low", reviewer="scope")
    item["location"]["section"] = None
    meta = _meta(tmp_path, [item], fence=True)
    assert _main(meta, _run_json(tmp_path, "scope"), tmp_path) == 0
    text = (tmp_path / "out" / "findings-report.md").read_text()
    assert "None" not in text and "| cat | (none)\n" in text


def test_plan_reviser_reads_findings_path() -> None:
    agent = Path(__file__).resolve().parents[2] / "agents" / "plan-reviser.md"
    assert "findings_path" in agent.read_text(encoding="utf-8")
