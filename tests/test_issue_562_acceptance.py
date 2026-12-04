import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "adversarial-plan-review"
SKILL = PLUGIN / "skills" / "adversarial-plan-review" / "SKILL.md"
sys.path.insert(0, str(PLUGIN / "scripts"))

import gate  # noqa: E402


def _estimate(tmp_path, tasks, total=None):
    p = tmp_path / "estimate.json"
    total = sum(t["estimated_loc"] for t in tasks) if total is None else total
    p.write_text(json.dumps({"estimated_loc_total": total, "tasks": tasks}))
    return p


def _task(name, loc):
    return {"task": name, "estimated_loc": loc, "files": [f"{name}.py"]}


def _run(tmp_path, capsys, estimate_path, *extra, allow_large="false"):
    out = tmp_path / "out" / "gate.json"
    rc = gate.main(
        [
            "--estimate-file",
            str(estimate_path),
            "--allow-large",
            allow_large,
            "--out",
            str(out),
            *extra,
        ]
    )
    assert rc == 0
    printed = json.loads(capsys.readouterr().out)
    assert json.loads(out.read_text()) == printed
    return printed


def test_cli_gated_overridden_skipped_proceed(tmp_path, capsys):
    """Criterion 1: CLI covers gated, overridden, skipped, proceed."""
    big = _estimate(tmp_path, [_task("a", 400)])
    r = _run(tmp_path, capsys, big)
    assert r["gated"] and not r["overridden"] and not r["estimator_failed"]
    r = _run(tmp_path, capsys, big, allow_large="true")
    assert r["overridden"] and not r["gated"]
    small = _estimate(tmp_path, [_task("a", 10)])
    r = _run(tmp_path, capsys, small, "--skip-below", "50")
    assert r["skipped"] and not r["gated"]
    r = _run(tmp_path, capsys, small)
    assert not (r["gated"] or r["overridden"] or r["skipped"])


def test_cli_fails_open_on_bad_input(tmp_path, capsys):
    """Criterion 1: sum mismatch and unreadable file -> estimator_failed."""
    bad = _estimate(tmp_path, [_task("a", 400)], total=999)
    for path in (bad, tmp_path / "missing.json"):
        r = _run(tmp_path, capsys, path)
        assert r["estimator_failed"] is True
        assert not (r["gated"] or r["overridden"] or r["skipped"])


def test_cli_out_tasks_sorted_descending(tmp_path, capsys):
    """Criterion 1: --out written with tasks sorted descending."""
    p = _estimate(tmp_path, [_task("a", 5), _task("b", 50), _task("c", 20)])
    r = _run(tmp_path, capsys, p)
    assert [t["estimated_loc"] for t in r["tasks"]] == [50, 20, 5]


def test_skill_does_not_import_gate():
    """Criterion 2: SKILL.md has no `from gate import`."""
    assert "from gate import" not in SKILL.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "needle",
    [
        "## Change-Size Gate — decompose-required",
        "### Split candidates (largest first)",
        "Plan review skipped: estimated",
    ],
)
def test_skill_keeps_gate_strings(needle):
    """Criterion 3: gate output strings still present in SKILL.md."""
    assert needle in SKILL.read_text(encoding="utf-8")
