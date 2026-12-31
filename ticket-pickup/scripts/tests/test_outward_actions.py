from typing import Any

from outward_actions import flag_not_done

CRIT = "The measured time(s) are posted as a comment on the epic."


def _row(**kw: Any) -> dict[str, Any]:
    return {"criterion": CRIT, "status": "Met", "notes": "", **kw}


def test_met_outward_row_without_url_flagged() -> None:
    row = _row(notes="measured 43 ms", outward=True)
    assert flag_not_done([row]) == 1
    assert row["status"] == "Not met"
    assert row["notes"].startswith("not done:")


def test_met_outward_row_with_url_kept() -> None:
    row = _row(
        notes="posted https://github.com/o/r/issues/5#issuecomment-9", outward=True
    )
    assert flag_not_done([row]) == 0
    assert row["status"] == "Met"


def test_row_without_outward_flag_kept() -> None:
    row = _row(criterion="The runner posts a review comment on the PR")
    assert flag_not_done([row]) == 0
    assert row["status"] == "Met"


def test_non_met_row_untouched() -> None:
    row = _row(status="Partial", outward=True)
    before = dict(row)
    assert flag_not_done([row]) == 0
    assert row == before


def test_outward_truthy_non_bool_ignored() -> None:
    row = _row(outward="true")
    assert flag_not_done([row]) == 0
    assert row["status"] == "Met"


def test_non_github_url_flagged() -> None:
    assert flag_not_done([_row(notes="see https://example.com/x", outward=True)]) == 1


def test_non_str_notes_skipped() -> None:
    row = _row(notes=None, outward=True)
    assert flag_not_done([row]) == 0
    assert row["status"] == "Met"
