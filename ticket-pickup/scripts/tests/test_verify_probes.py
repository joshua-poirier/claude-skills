import io
import json
import os
import pathlib
import sys
from typing import Any

import pytest
import verify_probes as vp


def _one(root: pathlib.Path, **probe: object) -> dict[str, Any]:
    return vp.verify([{"criterion": "c", **probe}], str(root))[0]


def test_file_exists(tmp_path: pathlib.Path) -> None:
    (tmp_path / "a.txt").write_text("hello")
    assert (
        _one(tmp_path, **{"class": "file-exists", "path": "a.txt"})["verdict"] == "pass"
    )
    assert (
        _one(tmp_path, **{"class": "file-exists", "path": "b.txt"})["verdict"] == "fail"
    )


@pytest.mark.parametrize(
    ("cls", "pattern", "verdict"),
    [
        ("pattern-present", "hel+o", "pass"),
        ("pattern-present", "nope", "fail"),
        ("pattern-absent", "nope", "pass"),
        ("pattern-absent", "hello", "fail"),
    ],
)
def test_pattern_classes(
    tmp_path: pathlib.Path, cls: str, pattern: str, verdict: str
) -> None:
    (tmp_path / "a.txt").write_text("hello")
    assert (
        _one(tmp_path, **{"class": cls, "path": "a.txt", "pattern": pattern})["verdict"]
        == verdict
    )


def test_patterns_are_line_anchored_and_bounded(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.txt").write_text("x\nhello\n")
    assert (
        _one(
            tmp_path,
            **{"class": "pattern-absent", "path": "a.txt", "pattern": "^hello"},
        )["verdict"]
        == "fail"
    )
    monkeypatch.setattr(vp, "_PATTERN_TIMEOUT_S", 1)
    (tmp_path / "b.txt").write_text("a" * 40 + "b")
    slow = _one(
        tmp_path, **{"class": "pattern-absent", "path": "b.txt", "pattern": "(a+)+$"}
    )
    assert slow["verdict"] == "fail"
    assert "timed out" in slow["detail"]


def test_invalid_probes_return_verdicts(tmp_path: pathlib.Path) -> None:
    (tmp_path / "a.txt").write_text("hello")
    os.symlink(tmp_path / "a.txt", tmp_path / "link.txt")
    (tmp_path / "test_real.py").write_text("")
    os.symlink(tmp_path / "test_real.py", tmp_path / "test_link.py")
    cases = [
        {"class": "file-exists", "path": "../a.txt"},
        {"class": "file-exists", "path": "/etc/hosts"},
        {"class": "file-exists", "path": "link.txt"},
        {"class": "pattern-present", "path": "a.txt", "pattern": "("},
        {"class": "shell", "path": "a.txt"},
        {"class": "test-passes", "test": "-x", "runner": ["pytest"]},
        {"class": "test-passes", "test": "test_t.py", "runner": ["curl"]},
        {"class": "test-passes", "test": "test_t.py"},
        {"class": "test-passes", "test": "test_t.py", "runner": ["npx", "-y", "evil"]},
        {
            "class": "test-passes",
            "test": "test_t.py",
            "runner": ["python3", "-m", "pip", "install", "x"],
        },
        {"class": "test-passes", "test": "test_t.py", "runner": ["./pytest"]},
        {"class": "test-passes", "test": "/tmp/x.py", "runner": ["pytest"]},
        {"class": "test-passes", "test": "../x.py", "runner": ["pytest"]},
        {"class": "test-passes", "test": "t.py\n", "runner": ["pytest"]},
        {"class": "test-passes", "test": "setup.py", "runner": ["pytest"]},
        {"class": "test-passes", "test": "test_link.py", "runner": ["pytest"]},
        {
            "class": "test-passes",
            "test": "tests\\test_x.py::test_y",
            "runner": ["pytest"],
        },
        {"class": "test-passes", "test": "test_t.py[a\\b]", "runner": ["pytest"]},
    ]
    assert [_one(tmp_path, **c)["verdict"] for c in cases] == ["invalid"] * len(cases)
    assert vp.verify(["not-a-dict"], str(tmp_path))[0]["verdict"] == "invalid"


def test_backslash_allowed_in_param_part(tmp_path: pathlib.Path) -> None:
    res = _one(
        tmp_path,
        **{
            "class": "test-passes",
            "test": "tests/test_x.py::test_y[a/\\udcff-b]",
            "runner": ["pytest"],
        },
    )
    assert (res["verdict"], res["detail"]) == ("fail", "test file not found")


def test_test_passes_pass_fail_and_timeout(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        vp, "_RUNNERS", {(sys.executable,)}
    )  # exact-match allowlist: no token regex to trip on '@' or spaces
    monkeypatch.setattr(vp, "_TIMEOUT_S", 1)
    for name, body in (
        ("test_ok.py", "print('== 1 passed in 0.01s ==')"),
        ("test_bad.py", "raise SystemExit(1)"),
        ("test_slow.py", "import time; time.sleep(5)"),
    ):
        (tmp_path / name).write_text(body)

    def run(t: str) -> dict[str, Any]:
        return _one(
            tmp_path, **{"class": "test-passes", "test": t, "runner": [sys.executable]}
        )

    assert [
        run(t)["verdict"] for t in ("test_ok.py", "test_bad.py", "test_slow.py")
    ] == [
        "pass",
        "fail",
        "fail",
    ]
    assert "timed out" in run("test_slow.py")["detail"]
    over = vp.verify(
        [
            {
                "criterion": "c",
                "class": "test-passes",
                "test": "test_ok.py",
                "runner": [sys.executable],
            }
        ],
        str(tmp_path),
        budget_s=0,
    )
    assert over[0]["detail"] == "verification budget exhausted"


def test_test_passes_rejects_skipped_and_xfailed(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = [sys.executable, "-m", "pytest"]
    monkeypatch.setattr(vp, "_RUNNERS", {tuple(runner)})
    (tmp_path / "test_x.py").write_text(
        "import pytest\n"
        "def test_ok(): pass\n"
        "@pytest.mark.skip\n"
        "def test_skip(): pass\n"
        "@pytest.mark.xfail\n"
        "def test_xfail(): assert False\n"
        "def test_runtime_skip(): pytest.skip('no')\n"
    )

    def verdict(t: str) -> str:
        probe = {"class": "test-passes", "test": t, "runner": runner}
        return _one(tmp_path, **probe)["verdict"]

    assert [
        verdict(f"test_x.py::{n}")
        for n in ("test_ok", "test_skip", "test_xfail", "test_runtime_skip")
    ] == ["pass", "fail", "fail", "fail"]
    assert verdict("test_x.py") == "fail"  # mixed run: a skip taints the whole id


def test_pattern_absent_does_not_pass_on_file_over_1mb(tmp_path: pathlib.Path) -> None:
    (tmp_path / "big.txt").write_text("x" * 1_000_001 + "needle")
    for cls in ("pattern-absent", "pattern-present"):
        r = _one(tmp_path, **{"class": cls, "path": "big.txt", "pattern": "needle"})
        assert (r["verdict"], "1 MB" in r["detail"]) == ("fail", True)


def test_aggregate_rows() -> None:

    def res(c: str, v: str, d: str = "") -> dict[str, Any]:
        return {"criterion": c, "verdict": v, "detail": d}

    out = vp.aggregate(
        ["ok", "none", "bad", "mixed", "ok"],
        [
            res("ok", "pass"),
            res("bad", "invalid", "path outside repo"),
            res("mixed", "pass"),
            res("mixed", "fail", "exit 1"),
            res("orphan", "fail"),
        ],
    )
    assert out["statuses"] == [
        "Met",
        "Partial (unverified: no probe)",
        "Partial (unverified: invalid: path outside repo)",
        "Partial (unverified: fail: exit 1)",
        "Met",
    ]
    assert (out["met"], out["verified_met"]) == (5, 2)


def test_main_never_raises(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    assert vp.main() == 1
    assert json.loads(capsys.readouterr().out)["results"] == []


def test_main_prints_results_and_statuses(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        sys, "stdin", io.StringIO(json.dumps({"met": ["c"], "probes": []}))
    )
    assert vp.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert out["statuses"] == ["Partial (unverified: no probe)"]
    assert (out["met"], out["verified_met"]) == (1, 0)
