import pickup_runner


def test_ac1_review_step_continues_past_denial() -> None:
    assert "adversarial_review" in pickup_runner.CONTINUE_PAST_DENIAL


def test_ac2_unvalidated_steps_still_halt_on_denial() -> None:
    halting = {"plan", "phase5_reviewer", "phase5_fixer", "acceptance", "web_check"}
    assert not halting & pickup_runner.CONTINUE_PAST_DENIAL
