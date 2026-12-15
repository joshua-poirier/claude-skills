"""Acceptance guards for #814: plan ponytail-review runs in a subagent."""

from tests._ticket_pickup_text import ticket_pickup_text

TEXT = " ".join(ticket_pickup_text().split())


def _step5() -> str:
    start = TEXT.index("5. Cheap plan-level over-engineering pass")
    return TEXT[start : TEXT.index("6. Invoke `adversarial-plan-review`")]


def test_ac1_ponytail_review_runs_in_subagent() -> None:
    step5 = _step5()
    assert "subagent through the Agent tool" in step5
    assert "`ponytail:ponytail-review`" in step5
    assert "Do not invoke ponytail-review in this session" in step5


def test_ac2_parent_continues_to_5b() -> None:
    step5 = _step5()
    assert "not a stopping point" in step5
    assert "continue to 5b in the same turn" in step5
