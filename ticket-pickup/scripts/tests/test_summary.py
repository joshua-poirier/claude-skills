# ruff: noqa: E501
import json
import pathlib
from typing import Any

import pytest
from summary import main, render

_USAGE = {
    "input_tokens": 1,
    "output_tokens": 2,
    "cache_creation_input_tokens": 3,
    "cache_read_input_tokens": 4,
}
_USAGE_TEXT = "in 1 / out 2 / cache-create 3 / cache-read 4"
_SUMMARY: dict[str, Any] = {
    "call_count": 5,
    "failure_count": 1,
    "working_set_bytes": 1234,
    "tokens": {
        "total": _USAGE,
        "by_phase": {"phase2": _USAGE},
        "unattributed": _USAGE,
    },
}
_TELEMETRY = f"""Telemetry:
  Model calls         — 5 (1 failed)
  Working-set (total) — 1234 bytes (ticket.md + implementation-plan.md + self-improvement.md)
  Tokens:
    total          — {_USAGE_TEXT}
    phase2         — {_USAGE_TEXT}
    unattributed   — {_USAGE_TEXT}
"""
_NOTES = {
    "profile": "code",
    "rationale": "touches scripts",
    "acceptance_test": "committed: tests/test_issue_7_acceptance.py",
    "web_check": "PASS",
    "ci": "passed",
    "merge_state": "up-to-date",
    "pr_ready": "not ready: CI is failed; merge state is stale",
}
_LOOP = {"tier": "opus", "trigger": "security", "rounds": 2, "outcome": "converged"}


def _record(**overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "notes": dict(_NOTES),
        "loop_review": dict(_LOOP),
        "scope_drift": {"undeclared": 0},
    }
    record.update(overrides)
    return record


def _full(
    loop: str = "Loop review:    opus — security, 2 round(s), converged",
    phase5: str = "no medium+ issues",
    drift: str = "none",
    head: str = "",
    tail: str = "",
) -> str:
    return f"""{head}Ticket pickup complete.

Ticket:  #7
Epic:    #3
Plan:    .context/implementation-plan.md
Review profile: code — touches scripts
{loop}
Scope drift:    {drift}
CI: passed
Merge state: up-to-date
PR: not ready: CI is failed; merge state is stale

Phases:
  Phase 1 — tickets read
  Phase 2 — plan written and reviewed
  Phase 3 — plan archived, implementation complete
  Phase 4 — adversarial review
  Phase 5 — loop review ({phase5})
  Phase 6 — acceptance criteria verified; acceptance test committed: tests/test_issue_7_acceptance.py; web check PASS

{_TELEMETRY}{tail}"""


def test_complete_converged_run() -> None:
    assert render(_record(), _SUMMARY, 7, 3, False) == _full()


def test_cap_reached_run() -> None:
    record = _record(loop_review={**_LOOP, "outcome": "cap-reached"})
    assert render(record, _SUMMARY, 7, 3, False) == _full(
        loop="Loop review:    opus — security, 2 round(s), cap-reached",
        phase5="stopped: cap-reached",
    )


def test_handed_off_variant() -> None:
    notes = {"variant": "handed-off", "sub_issue_count": "3"}
    assert render({"notes": notes}, None, 7, None, False) == (
        "Ticket pickup handed off.\n"
        "\n"
        "Ticket:  #7 — auto-decomposed into 3 sub-issue(s)\n"
        "Phases:\n"
        "  Phase 1 — tickets read\n"
        "  Phase 2 — plan written, reviewed, and decomposed → handed off to "
        "/epic-pickup --epic 7\n"
        "  Phases 3-6 — not run by this invocation; see /epic-pickup's own "
        "terminal summary\n"
    )


def test_decomposed_no_handoff_variant() -> None:
    notes = {"variant": "decomposed-no-handoff", "sub_issue_count": "3"}
    assert render({"notes": notes}, None, 7, 9, False) == (
        "Ticket pickup stopped — decomposed, not handed off.\n"
        "\n"
        "Ticket:  #7 — auto-decomposed into 3 sub-issue(s)\n"
        "Phases:\n"
        "  Phase 1 — tickets read\n"
        "  Phase 2 — plan written, reviewed, and decomposed; no handoff "
        "(this run is an /epic-pickup node)\n"
        "  Phases 3-6 — not run by this invocation; re-plan epic #9 to pick up "
        "the new sub-issues\n"
    )


def test_no_pr_variant() -> None:
    out = render({"notes": {"variant": "no-pr"}}, None, 7, None, False)
    assert out == (
        "Ticket pickup complete — no tracked change, no PR.\n"
        "\n"
        "Ticket:  #7\n"
        "Phases:\n"
        "  Phase 1 — tickets read\n"
        "  Phases 2-3 — run; the ticket needed no tracked change\n"
        "  Phases 4-6 — not run (no PR)\n"
    )
    assert "decomposed" not in out


def test_decomposed_epic_na() -> None:
    notes = {"variant": "decomposed-no-handoff", "sub_issue_count": "3"}
    out = render({"notes": notes}, None, 7, None, False)
    assert "re-plan epic n/a to pick up" in out


def test_handed_off_warnings() -> None:
    notes = {"variant": "handed-off", "sub_issue_count": "2", "warning": ["w1"]}
    out = render({"notes": notes}, None, 7, None, False)
    assert out.endswith("terminal summary\n\nWarnings:\n  - w1\n")


def test_web_check_fail_first_line() -> None:
    record = _record(notes={**_NOTES, "web_check": "FAIL"})
    out = render(record, _SUMMARY, 7, 3, False)
    expected = _full().replace("web check PASS", "web check FAIL")
    assert out == 'WEB CHECK FAIL — see the PR\'s "Web check" section.\n' + expected


def test_plan_review_skipped_suffix() -> None:
    record = _record(notes={**_NOTES, "plan_review_skipped": "true"})
    out = render(record, _SUMMARY, 7, 3, False)
    assert (
        "Review profile: code — touches scripts — plan review skipped (small)\n" in out
    )


_NO_RUN_JSON = """Ticket pickup complete.

Ticket:  #7
Epic:    n/a
Plan:    .context/implementation-plan.md
Review profile: unavailable — unavailable
Loop review:    unavailable this run
Scope drift:    unavailable
CI: unavailable
Merge state: unavailable
PR: unavailable

Phases:
  Phase 1 — tickets read
  Phase 2 — plan written and reviewed
  Phase 3 — plan archived, implementation complete
  Phase 4 — adversarial review
  Phase 5 — loop review (outcome unavailable)
  Phase 6 — acceptance criteria verified; acceptance test unavailable; web check unavailable

Telemetry:
  Model calls         — 0 (0 failed)
  Working-set (total) — 0 bytes (ticket.md + implementation-plan.md + self-improvement.md)
  Tokens: unavailable (CLAUDE_CODE_SESSION_ID unset)
"""


def test_no_run_json_all_unavailable(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    d = str(tmp_path)
    assert main(["--run-dir", d, "--context-dir", d, "--ticket", "7"]) == 0
    assert capsys.readouterr().out == _NO_RUN_JSON
    assert render({}, None, 7, None, False).startswith("Ticket pickup complete.")


def test_tokens_lines_render() -> None:
    assert _TELEMETRY in render(_record(), _SUMMARY, 7, 3, False)


_ZERO = dict.fromkeys(_USAGE, 0)


def _with_tokens(**extra: Any) -> dict[str, Any]:
    return {**_SUMMARY, "tokens": {**_SUMMARY["tokens"], **extra}}


def test_child_token_lines_render() -> None:
    ones = dict.fromkeys(_USAGE, 1)
    children = {**_ZERO, "input_tokens": 5}
    out = render(
        _record(), _with_tokens(controller=ones, children=children), 7, 3, False
    )
    expected = [
        f"    total          — {_USAGE_TEXT}",
        "    controller     — in 1 / out 1 / cache-create 1 / cache-read 1",
        "    children       — in 5 / out 0 / cache-create 0 / cache-read 0",
        f"    phase2         — {_USAGE_TEXT}",
    ]
    assert "\n".join(expected) + "\n" in out


def test_no_children_renders_as_today() -> None:
    baseline = render(_record(), _SUMMARY, 7, 3, False)
    zero = _with_tokens(controller=_USAGE, children=_ZERO)
    out = render(_record(), zero, 7, 3, False)
    assert out == baseline
    assert "controller" not in out and "children" not in out


def test_tokens_null_renders_reason() -> None:
    summary = {**_SUMMARY, "tokens": {"tokens": None, "reason": "no session"}}
    out = render(_record(), summary, 7, 3, False)
    assert "  Tokens: unavailable (no session)\n" in out


def test_telemetry_unavailable() -> None:
    out = render(_record(), None, 7, 3, False)
    assert out.endswith("\n\nTelemetry: unavailable this run\n")


def test_improve_review_and_warnings() -> None:
    notes = {
        **_NOTES,
        "context_builder": "written",
        "sibling_2a": "2 issue(s) filed",
        "sibling_2b": "skipped: small",
        "warning": ["first", "second"],
    }
    assert render(_record(notes=notes), _SUMMARY, 7, 3, True) == _full(
        tail=(
            "\n"
            "Improve-review (see Phase 6 output above for issue URLs):\n"
            "  Context builder          — written\n"
            "  Sibling 2a (review)      — 2 issue(s) filed\n"
            "  Sibling 2b (plan-review) — skipped: small\n"
            "\n"
            "Warnings:\n"
            "  - first\n"
            "  - second\n"
        ),
    ).replace("web check PASS\n", "web check PASS (+ improve-review issues filed)\n")
    plain = render(_record(), _SUMMARY, 7, 3, False)
    assert "Improve-review" not in plain
    assert "Warnings:" not in plain


def test_scope_drift_zero_is_none() -> None:
    out = render(_record(), _SUMMARY, 7, 3, False)
    assert "Scope drift:    none\n" in out
    out = render(_record(scope_drift={"undeclared": 2}), _SUMMARY, 7, 3, False)
    assert "Scope drift:    2 undeclared file(s)\n" in out


def test_corrupt_run_json_is_unavailable(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    (tmp_path / "run.json").write_text("{not json")
    d = str(tmp_path)
    assert main(["--run-dir", d, "--context-dir", d, "--ticket", "7"]) == 0
    assert "Scope drift:    unavailable" in capsys.readouterr().out


@pytest.mark.parametrize("content", ["[1, 2]", '{"loop_review": null, "notes": []}'])
def test_list_run_json_and_null_loop_review(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    content: str,
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    (tmp_path / "run.json").write_text(content)
    d = str(tmp_path)
    assert main(["--run-dir", d, "--context-dir", d, "--ticket", "7"]) == 0
    out = capsys.readouterr().out
    assert "Loop review:    unavailable this run" in out
    assert "Traceback" not in out


def test_loop_review_missing_fields() -> None:
    record = _record(loop_review={"tier": "opus", "rounds": 1, "outcome": "converged"})
    out = render(record, _SUMMARY, 7, 3, False)
    assert "Loop review:    opus — none, 1 round(s), converged\n" in out
    record = _record(loop_review={"tier": "opus"})
    out = render(record, _SUMMARY, 7, 3, False)
    assert "Loop review:    opus — none, unavailable round(s), unavailable\n" in out


def test_epic_fallback_order(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    d = str(tmp_path)
    base = ["--run-dir", d, "--context-dir", d, "--ticket", "7"]
    (tmp_path / "run.json").write_text(json.dumps({"epic": 5}))
    main(base)
    assert "Epic:    #5\n" in capsys.readouterr().out
    main([*base, "--epic", "9"])
    assert "Epic:    #9\n" in capsys.readouterr().out
    (tmp_path / "run.json").write_text(json.dumps({"epic": None}))
    main(base)
    assert "Epic:    n/a\n" in capsys.readouterr().out


def test_control_chars_stripped() -> None:
    record = _record(
        notes={**_NOTES, "rationale": "\x1b[31mred\nline\u202e\u200b\u2028\u2029"}
    )
    out = render(record, _SUMMARY, 7, 3, False)
    assert "\x1b" not in out
    assert "Review profile: code — [31mredline\n" in out


def test_render_exception_prints_fallback(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)

    def boom(*_: Any) -> str:
        raise RuntimeError

    monkeypatch.setattr("summary.render", boom)
    d = str(tmp_path)
    assert main(["--run-dir", d, "--context-dir", d, "--ticket", "7"]) == 0
    assert capsys.readouterr().out == "Terminal summary unavailable this run\n"


@pytest.mark.parametrize("argv", [["--epic", ""], ["--ticket", "x"], []])
def test_bad_args_exit_zero(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(argv) == 0
    assert capsys.readouterr().out == "Terminal summary unavailable this run\n"


def test_bool_count_is_unavailable() -> None:
    out = render(_record(), {**_SUMMARY, "call_count": True}, 7, 3, False)
    assert "  Model calls         — unavailable (" in out


def test_warnings_from_earlier_attempts_are_labelled() -> None:
    notes = {**_NOTES, "warning": ["old", "new"], "warning_attempt": [1, 2]}
    record = {**_record(notes=notes), "attempt": 2}
    out = render(record, _SUMMARY, 7, 3, False)
    assert "  - old (earlier attempt)\n  - new\n" in out


def test_warnings_without_attempt_data_are_current() -> None:
    notes = {**_NOTES, "warning": ["a"]}
    out = render(_record(notes=notes), _SUMMARY, 7, 3, False)
    assert "(earlier attempt)" not in out
    assert out.endswith("Warnings:\n  - a\n")


def test_legacy_warnings_are_earlier_once_run_has_resumed() -> None:
    notes = {**_NOTES, "warning": ["a"]}
    out = render({**_record(notes=notes), "attempt": 2}, _SUMMARY, 7, 3, False)
    assert out.endswith("Warnings:\n  - a (earlier attempt)\n")


def test_main_renders_jira_ticket_and_warnings(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    d = str(tmp_path)
    record = _record(notes={**_NOTES, "warning": ["ticket claim skipped: x"]})
    (tmp_path / "run.json").write_text(json.dumps(record))
    main(
        ["--run-dir", d, "--context-dir", d, "--ticket", "PROJ-123", "--epic", "PROJ-1"]
    )
    out = capsys.readouterr().out
    assert "Ticket:  PROJ-123\n" in out and "Epic:    PROJ-1\n" in out
    assert "  - ticket claim skipped: x\n" in out


def test_render_keeps_stored_jira_epic() -> None:
    record = {**_record(), "epic": "PROJ-1"}
    out = render(record, _SUMMARY, "PROJ-123", None, False)
    assert "Epic:    PROJ-1\n" in out


@pytest.mark.parametrize("ticket", ["x", "", "0"])
def test_main_invalid_ticket_prints_fallback(
    tmp_path: pathlib.Path, ticket: str, capsys: pytest.CaptureFixture[str]
) -> None:
    d = str(tmp_path)
    assert main(["--run-dir", d, "--context-dir", d, "--ticket", ticket]) == 0
    assert capsys.readouterr().out == "Terminal summary unavailable this run\n"
