import json

import copilot_review as cr
import pytest

BOT = "copilot-pull-request-reviewer[bot]"
TOKEN = "ghp_" + "a" * 36
PULL = json.dumps({"head": {"sha": "new"}, "node_id": "PR_x"})


def _next(value):
    item = value.pop(0) if isinstance(value, list) else value
    if isinstance(item, Exception):
        raise item
    return item


def _shell(pull=PULL, reviews="[]", graphql=None):
    def run(cmd):
        joined = " ".join(cmd)
        if "graphql" in joined:
            return _next(graphql)
        if "/reviews" in joined:
            return _next(reviews)
        return _next(pull)

    return run


def _wait(shell, timeout=60):
    now = [0.0]
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    result = cr.wait(
        7,
        "o/r",
        shell,
        timeout=timeout,
        interval=30,
        sleep=sleep,
        clock=lambda: now[0],
    )
    return result, slept


def _review(id, sha="new", login=BOT):
    return {"id": id, "commit_id": sha, "user": {"login": login}}


def _mutation(success, failure=None):
    body = {"success": success, "failureReason": failure}
    return json.dumps({"data": {"requestCopilotCodeReview": body}})


@pytest.mark.parametrize(
    "response", [_mutation(True), _mutation(False, "REQUEST_CONFLICT")]
)
def test_ac2_requested(response):
    assert cr.request(7, "o/r", _shell(graphql=response)) == {"status": "requested"}


def test_ac2_unavailable_reason_is_redacted():
    result = cr.request(7, "o/r", _shell(graphql=RuntimeError(f"denied {TOKEN}")))
    assert result["status"] == "unavailable"
    assert result["reason"]
    assert TOKEN not in result["reason"]


def test_ac3_highest_id_across_pages():
    pages = json.dumps([_review(9)]) + "\n" + json.dumps([_review(4)])
    result, _ = _wait(_shell(reviews=pages))
    assert result == {"status": "reviewed", "review_id": 9, "head_sha": "new"}


def test_ac4_ignores_non_matching_reviews():
    noise = [
        _review(8, sha="old"),
        _review(9, login="someone"),
        {"id": 10, "commit_id": "new", "user": None},
    ]
    result, _ = _wait(_shell(reviews=json.dumps(noise + [_review(2)])))
    assert result["review_id"] == 2


def test_ac5_failed_poll_then_review():
    shell = _shell(pull=[RuntimeError("boom"), PULL], reviews=json.dumps([_review(3)]))
    result, _ = _wait(shell)
    assert result["status"] == "reviewed"


def test_ac5_successful_poll_clears_error():
    result, _ = _wait(_shell(pull=[RuntimeError("boom"), PULL]), timeout=30)
    assert result == {"status": "timeout", "reason": None}


def test_ac6_timeout_reason_is_redacted_last_error():
    errors = [RuntimeError("first"), RuntimeError(f"last {TOKEN}")]
    result, _ = _wait(_shell(pull=errors), timeout=30)
    assert result["status"] == "timeout"
    assert "last" in result["reason"]
    assert TOKEN not in result["reason"]


@pytest.mark.parametrize("timeout, expected", [(0, []), (45, [30, 15])])
def test_ac7_polls_and_respects_deadline(timeout, expected):
    result, slept = _wait(_shell(reviews=json.dumps([])), timeout=timeout)
    assert result["status"] == "timeout"
    assert slept == expected


def test_ac7_polls_once_with_zero_timeout():
    result, _ = _wait(_shell(reviews=json.dumps([_review(1)])), timeout=0)
    assert result["status"] == "reviewed"


@pytest.mark.parametrize(
    "graphql, status, code",
    [(_mutation(True), "requested", 0), (KeyError(TOKEN), "failed", 1)],
)
def test_ac8_main_prints_one_json_line(monkeypatch, capsys, graphql, status, code):
    monkeypatch.setattr(cr, "_default_run_shell", _shell(graphql=graphql))
    assert cr.main(["request", "--pr", "7", "--repo", "o/r"]) == code
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1
    assert json.loads(out)["status"] == status
    assert TOKEN not in out
