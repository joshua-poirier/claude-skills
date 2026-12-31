from typing import Any

from outward_actions import flag_not_done

URL = "https://github.com/o/r/issues/1#issuecomment-2"


def _row(**kw: Any) -> dict[str, Any]:
    return {"criterion": "posted comment", "status": "Met", "notes": "", **kw}


def test_ac2_flags_outward_met_row_without_url_and_returns_count() -> None:
    rows = [_row(outward=True, notes="posted it"), _row(outward=True, notes="done")]
    assert flag_not_done(rows) == 2
    for row in rows:
        assert row["status"] == "Not met"
        assert row["notes"] == "not done: no URL of the action recorded"


def test_ac2_keeps_outward_row_with_github_url() -> None:
    row = _row(outward=True, notes=f"see {URL}")
    assert flag_not_done([row]) == 0
    assert row["status"] == "Met"


def test_ac2_ignores_rows_not_outward_or_not_met() -> None:
    plain = _row(notes="no url")
    falsy = _row(outward="yes", notes="no url")
    unmet = _row(outward=True, status="Not met", notes="no url")
    assert flag_not_done([plain, falsy, unmet]) == 0
    assert plain["status"] == "Met"
    assert falsy["status"] == "Met"
    assert unmet["notes"] == "no url"
