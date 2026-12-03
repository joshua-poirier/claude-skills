import json
import pathlib

import build_self_improvement as bsi
import pytest

PLAN = ".context/implementation-plan.md"
STALE = "Plan-review record: stale/missing — "


class Shell:
    def __init__(self):
        self.calls = []

    def __call__(self, cmd):
        self.calls.append(cmd)
        if cmd[:3] == ["gh", "pr", "view"]:
            return json.dumps(
                {
                    "number": 7,
                    "url": "https://example.test/7",
                    "comments": [],
                    "reviews": [],
                }
            )
        if cmd[:2] == ["gh", "api"]:
            return "[]"
        return " a.py | 1 +\n"

    def fetches(self):
        return [c for c in self.calls if c[:2] == ["git", "fetch"]]


@pytest.fixture(autouse=True)
def _cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def put(path, data):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data if isinstance(data, str) else json.dumps(data))


def healthy(tmp_path, verdicts=True, log=None):
    put(PLAN, "plan")
    put(
        ".adversarial-plan-review/run.json",
        {
            "run_id": "r1",
            "plan_path": str(tmp_path / PLAN),
            "mode": "apply",
            "reviewers": ["triage"],
        },
    )
    put(".adversarial-plan-review/ledger.json", {"issues": []})
    if verdicts:
        put(".adversarial-plan-review/verdicts-round-1.json", {"verdicts": []})
    if log:
        put("adversarial-plan-review-log/r1.json", log)


def run_id_json(tmp_path, **over):
    return {"run_id": "r1", "plan_path": str(tmp_path / PLAN)} | over


def sections(text):
    parts = text.split("\n## ")
    return {p.split("\n", 1)[0].removeprefix("## "): p for p in parts[1:]}


def build(tmp_path, base="origin/main"):
    shell = Shell()
    out = tmp_path / "si.md"
    result = bsi.build(str(out), shell, base=base)
    return result, out.read_text(encoding="utf-8"), shell


def test_stale_state_markers(tmp_path):
    """Tests cover each of the four stale-state conditions and assert the exact marker line."""  # noqa: E501
    head = "## Plan-Review Record\n"
    rj = ".adversarial-plan-review/run.json"

    assert bsi.plan_review_section() == (
        head + STALE + f"{rj} is missing or unreadable\n"
    )

    put(rj, {"run_id": "r1"})
    absent = (
        head + STALE + "its plan_path field is absent, or is not an absolute path\n"
    )
    assert bsi.plan_review_section() == absent

    put(rj, run_id_json(tmp_path))
    assert bsi.plan_review_section() == (
        head + STALE + "the plan_path file no longer exists on disk\n"
    )

    put(PLAN, "plan")
    other = tmp_path / "other.md"
    other.write_text("x")
    put(rj, run_id_json(tmp_path, plan_path=str(other)))
    assert bsi.plan_review_section() == (
        head + STALE + "plan_path does not resolve to this run's plan\n"
    )


def test_skipped_small(tmp_path):
    """A test covers `skipped-small` and asserts the section is exactly the one marker line."""  # noqa: E501
    healthy(tmp_path, log={"outcome": "skipped-small"})
    assert bsi.plan_review_section() == (
        "## Plan-Review Record\n"
        "Plan-review record: skipped-small — no ledger/verdicts (plan review skipped)\n"
    )


def test_missing_verdicts_not_present_and_ledger_unchanged(tmp_path):
    """A test asserts a missing `verdicts-round-1.json` writes the `not present` line and that `ledger.json` on disk is byte-identical before and after the run."""  # noqa: E501
    healthy(tmp_path, verdicts=False)
    ledger = tmp_path / ".adversarial-plan-review/ledger.json"
    before = ledger.read_bytes()
    _, text, _ = build(tmp_path)
    assert (
        "verdicts-round-1.json not present — no findings were curated this run."
        in sections(text)["Plan-Review Record"]
    )
    assert ledger.read_bytes() == before


def test_bad_base_fails_without_commands(tmp_path, monkeypatch, capsys):
    """A test asserts `--base 'origin/--upload-pack=x'` exits non-zero with `"status": "failed"` and runs no `git fetch`."""  # noqa: E501
    shell = Shell()
    monkeypatch.setattr(bsi, "_default_run_shell", shell)
    code = bsi.main(
        ["--out", str(tmp_path / "si.md"), "--base", "origin/--upload-pack=x"]
    )
    assert code != 0
    assert json.loads(capsys.readouterr().out)["status"] == "failed"
    assert shell.fetches() == []


def test_non_origin_base_skips_fetch(tmp_path):
    """A test asserts a non-`origin/` base runs no fetch."""
    _, _, shell = build(tmp_path, base="feature-branch")
    assert shell.fetches() == []


def test_healthy_heading_order(tmp_path):
    """A test asserts the full output for a healthy fixture contains the headings `## PR Record`, `## Copilot Record`, `## Plan-Review Record`, `## Implementation Record` in that order."""  # noqa: E501
    healthy(tmp_path)
    _, text, _ = build(tmp_path)
    names = [
        "PR Record",
        "Copilot Record",
        "Plan-Review Record",
        "Implementation Record",
    ]
    idx = [text.index(f"## {n}\n") for n in names]
    assert idx == sorted(idx)
