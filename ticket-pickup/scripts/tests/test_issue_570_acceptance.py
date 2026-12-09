import pathlib

import pytest
from run_state import init_run, record_note
from summary import main, render

USAGE = {
    "input_tokens": 1,
    "output_tokens": 2,
    "cache_creation_input_tokens": 3,
    "cache_read_input_tokens": 4,
}
NOTES = {
    "profile": "code",
    "rationale": "r",
    "acceptance_test": "ok",
    "web_check": "PASS",
}


def rec(**loop):
    return {
        "notes": dict(NOTES),
        "loop_review": {
            "tier": "opus",
            "trigger": None,
            "rounds": 1,
            "outcome": "converged",
            **loop,
        },
        "scope_drift": {"undeclared": 0},
    }


def test_converged_and_cap_reached_render():
    # AC: complete converged run; cap-reached run (`stopped: cap-reached`)
    out = render(rec(), None, 7, 3, False)
    assert out.startswith("Ticket pickup complete.\n")
    assert "Phase 5 — loop review (no medium+ issues)" in out
    assert "Phase 5 — loop review (stopped: cap-reached)" in render(
        rec(outcome="cap-reached"), None, 7, 3, False
    )


def test_handed_off_variant():
    # AC: handed-off variant
    r = {"notes": {"variant": "handed-off", "sub_issue_count": "3"}}
    out = render(r, None, 7, None, False)
    assert out.startswith("Ticket pickup handed off.\n")
    assert "auto-decomposed into 3 sub-issue(s)" in out
    assert "/epic-pickup --epic 7" in out


def test_decomposed_no_handoff_variant():
    # AC: decomposed-no-handoff variant
    r = {"notes": {"variant": "decomposed-no-handoff", "sub_issue_count": "2"}}
    out = render(r, None, 7, 3, False)
    assert out.startswith("Ticket pickup stopped — decomposed, not handed off.\n")
    assert "re-plan epic #3" in out


def test_web_check_fail_first_line():
    # AC: `web_check` = `FAIL` first line
    r = rec()
    r["notes"]["web_check"] = "FAIL"
    first = render(r, None, 7, 3, False).splitlines()[0]
    assert first.startswith("WEB CHECK FAIL")


def test_no_run_json_exits_zero(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
):
    # AC: run dir with no `run.json` (all `unavailable`, exit 0)
    d = str(tmp_path)
    assert main(["--run-dir", d, "--context-dir", d, "--ticket", "7"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Ticket pickup complete.\n")
    assert "Loop review:    unavailable this run" in out
    assert "Scope drift:    unavailable" in out


def test_tokens_lines_and_null_reason():
    # AC: `Tokens:` lines render from a `summarize` result; null tokens renders
    # `Tokens: unavailable (<reason>)`
    ok = {
        "call_count": 1,
        "failure_count": 0,
        "working_set_bytes": 5,
        "tokens": {"total": USAGE, "by_phase": {}},
    }
    out = render(rec(), ok, 7, 3, False)
    assert "  Tokens:\n" in out
    assert "in 1 / out 2 / cache-create 3 / cache-read 4" in out
    null = {**ok, "tokens": {"tokens": None, "reason": "no session"}}
    assert "  Tokens: unavailable (no session)\n" in render(rec(), null, 7, 3, False)


def test_record_note_allowed_warning_and_rejected(tmp_path: pathlib.Path):
    # AC: `record-note` for an allowed key, the `warning` list, and a rejected unknown
    # key
    d = str(tmp_path)
    init_run(d, "ticket", 7, None, "abc")
    assert record_note(d, "web_check", "PASS")["notes"]["web_check"] == "PASS"
    record_note(d, "warning", "a")
    assert record_note(d, "warning", "b")["notes"]["warning"] == ["a", "b"]
    with pytest.raises(ValueError):
        record_note(d, "bogus", "x")
