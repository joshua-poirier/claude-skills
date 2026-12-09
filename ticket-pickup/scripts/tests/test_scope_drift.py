import json
import pathlib

import pytest
import scope_drift

PLAN = """\
### Task 1: thing

**Files:**
- Create: `ticket-pickup/scripts/new.py`
- Modify: ticket-pickup/scripts/old.py:10-20
- Modify: ticket-pickup/scripts/old.py:7
- Modify: ./ticket-pickup/scripts/ranges.py:10-20, 30-40
- Test: ticket-pickup/scripts/tests/test_new.py
- Delete: ticket-pickup/scripts/gone.py

Some prose.
- Create: nope.py
"""


def _git(out: str):
    def run_git(cmd: list[str]) -> str:
        assert cmd[:2] == ["git", "-c"]
        assert "base...HEAD" in cmd
        return out

    return run_git


def _write(tmp_path: pathlib.Path, text: str = PLAN) -> str:
    plan = tmp_path / "plan.md"
    plan.write_text(text)
    return str(plan)


def test_parse_declared_strips_ranges_and_ignores_prose() -> None:
    assert scope_drift.parse_declared(PLAN) == {
        "ticket-pickup/scripts/new.py",
        "ticket-pickup/scripts/old.py",
        "ticket-pickup/scripts/ranges.py",
        "ticket-pickup/scripts/tests/test_new.py",
        "ticket-pickup/scripts/gone.py",
    }


def test_compute_reports_undeclared_untouched_and_counts_test_as_declared(
    tmp_path: pathlib.Path,
) -> None:
    changed = (
        "ticket-pickup/scripts/new.py\n"
        "ticket-pickup/scripts/old.py\n"
        "ticket-pickup/scripts/tests/test_new.py\n"
        "./ticket-pickup/scripts/ranges.py\n"
        "README.md\n"
    )
    result = scope_drift.compute(_write(tmp_path), "base", _git(changed))
    assert result["undeclared"] == ["README.md"]
    assert result["untouched"] == ["ticket-pickup/scripts/gone.py"]
    assert "ticket-pickup/scripts/tests/test_new.py" in result["changed"]  # type: ignore[operator]


def test_compute_git_failure_returns_error(tmp_path: pathlib.Path) -> None:
    def boom(cmd: list[str]) -> str:
        raise RuntimeError("bad revision")

    result = scope_drift.compute(_write(tmp_path), "base", boom)
    assert set(result) == {"error"}
    assert "bad revision" in str(result["error"])


def test_compute_unreadable_plan_returns_error(tmp_path: pathlib.Path) -> None:
    result = scope_drift.compute(str(tmp_path / "missing.md"), "base", _git(""))
    assert set(result) == {"error"}


def test_compute_invalid_utf8_plan_returns_error(tmp_path: pathlib.Path) -> None:
    plan = tmp_path / "plan.md"
    plan.write_bytes(b"\xff\xfe\x00bad")
    result = scope_drift.compute(str(plan), "base", _git(""))
    assert set(result) == {"error"}


def test_main_prints_one_json_line_and_exits_zero_on_error(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = scope_drift.main(["--plan", str(tmp_path / "missing.md"), "--base", "x"])
    out = capsys.readouterr().out.strip().splitlines()
    assert code == 0
    assert len(out) == 1
    assert "error" in json.loads(out[0])


def test_parse_declared_accepts_parenthesised_annotation() -> None:
    plan = "**Files:**\n- Modify (rewrite): `a.py`\n- Test: `tests/test_a.py`\n"
    assert scope_drift.parse_declared(plan) == {"a.py", "tests/test_a.py"}


def test_parse_declared_skips_unreadable_list_item_and_keeps_block_open() -> None:
    plan = "**Files:**\n- Create: a.py\n- See also: notes\n- Test: b.py\n"
    assert scope_drift.parse_declared(plan) == {"a.py", "b.py"}


def test_parse_declared_prose_line_still_ends_block() -> None:
    plan = "**Files:**\n- Create: a.py\nSome prose.\n- Test: b.py\n"
    assert scope_drift.parse_declared(plan) == {"a.py"}
