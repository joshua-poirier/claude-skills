from typing import Any

import bug_loop
import pytest
from bug_loop import parent_in_flight


def _with_parent(monkeypatch: pytest.MonkeyPatch, parent: int | None) -> None:
    url = f"https://api.github.com/repos/o/r/issues/{parent}" if parent else None
    payload: dict[str, Any] = {"parent_issue_url": url}
    monkeypatch.setattr(bug_loop, "_gh_json", lambda *_a: payload)


def test_ac1_sub_issue_of_skipped_parent_is_in_flight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_parent(monkeypatch, 842)
    assert parent_in_flight("o/r", {"number": 851}, {842}, [], [])


def test_ac2_sub_issue_of_idle_parent_is_not_in_flight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_parent(monkeypatch, 7)
    assert not parent_in_flight("o/r", {"number": 900}, {842}, [], [])


def test_ac2_issue_without_parent_is_not_in_flight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_parent(monkeypatch, None)
    assert not parent_in_flight("o/r", {"number": 901}, {842}, [], [])
