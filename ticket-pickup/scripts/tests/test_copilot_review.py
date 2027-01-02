import json

import copilot_review as cr
import pytest

BOT = "copilot-pull-request-reviewer[bot]"
PULL = "pulls/7 "
REVIEWS = "--paginate repos/o/r/pulls/7/reviews"
TOKEN = "ghp_" + "a" * 36


def make_shell(responses):
    def run(cmd):
        joined = " ".join(cmd) + " "
        for key, value in responses.items():
            if key in joined:
                value = value.pop(0) if isinstance(value, list) else value
                if isinstance(value, Exception):
                    raise value
                return value
        raise AssertionError(f"unexpected command {cmd}")

    return run


def outcome(success, reason=None):
    payload = {"success": success, "failureReason": reason}
    return json.dumps({"data": {"requestCopilotCodeReview": payload}})


def run_request(response):
    shell = make_shell({"graphql": response, PULL: '{"node_id": "PR_x"}'})
    return cr.request(7, "o/r", shell)


def review(id, sha, login=BOT, body=""):
    return {"id": id, "commit_id": sha, "user": {"login": login}, "body": body}


def run_wait(reviews, timeout=60):
    now = [0.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    shell = make_shell({REVIEWS: reviews, PULL: '{"head": {"sha": "new"}}'})
    out = cr.wait(
        7, "o/r", shell, timeout=timeout, interval=30, sleep=sleep, clock=lambda: now[0]
    )
    return out, sleeps


@pytest.mark.parametrize(
    "response", [outcome(True), outcome(False, "REQUEST_CONFLICT")]
)
def test_request_requested(response):
    assert run_request(response) == {"status": "requested"}


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (outcome(False, "APP_NOT_INSTALLED"), "APP_NOT_INSTALLED"),
        (RuntimeError(f"not enabled {TOKEN}"), "not enabled"),
    ],
)
def test_request_unavailable(response, reason):
    out = run_request(response)
    assert out["status"] == "unavailable"
    assert reason in out["reason"]
    assert TOKEN not in out["reason"]


def test_wait_returns_latest_review_of_head_across_pages():
    pages = json.dumps([review(1, "old"), review(3, "new")]) + json.dumps(
        [review(2, "new")]
    )
    out, _ = run_wait(pages)
    assert out == {"status": "reviewed", "review_id": 3, "head_sha": "new"}


@pytest.mark.parametrize(
    "notice",
    [
        "Copilot was unable to review this pull request: quota limit.",
        "Copilot encountered an error and was unable to review this pull request.",
    ],
)
def test_wait_reports_an_unable_to_review_notice_at_the_deadline(notice):
    out, sleeps = run_wait(json.dumps([review(2, "new", body=notice)]))
    assert out == {"status": "timeout", "reason": notice}
    assert sleeps == [30, 30]


def test_wait_accepts_a_review_that_arrives_after_a_stale_notice():
    notice = review(2, "new", body="Copilot was unable to review this pull request.")
    out, _ = run_wait([json.dumps([notice]), json.dumps([notice, review(3, "new")])])
    assert out["review_id"] == 3


@pytest.mark.parametrize(
    "body",
    ["## Overview\nHandles Copilot being unable to review.", None],
)
def test_wait_accepts_a_real_review_after_a_notice(body):
    notice = review(2, "new", body="Copilot was unable to review this pull request.")
    out, _ = run_wait(json.dumps([notice, review(3, "new", body=body)]))
    assert out["review_id"] == 3


def test_wait_ignores_old_commits_and_other_reviewers():
    deleted = {"id": 3, "commit_id": "new", "user": None}
    out, _ = run_wait(
        json.dumps([review(1, "old"), review(2, "new", "human"), deleted])
    )
    assert out == {"status": "timeout", "reason": None}


def test_wait_survives_a_failed_poll():
    out, _ = run_wait([RuntimeError("HTTP 502"), json.dumps([review(2, "new")])])
    assert out["status"] == "reviewed"


def test_wait_timeout_reports_last_error():
    out, _ = run_wait(RuntimeError(f"HTTP 502 {TOKEN}"))
    assert out["status"] == "timeout"
    assert "HTTP 502" in out["reason"]
    assert TOKEN not in out["reason"]


def test_wait_successful_poll_clears_the_error():
    out, _ = run_wait([RuntimeError("HTTP 502"), "[]", "[]"])
    assert out == {"status": "timeout", "reason": None}


@pytest.mark.parametrize(("timeout", "expected"), [(45, [30, 15]), (0, [])])
def test_wait_never_sleeps_past_the_deadline(timeout, expected):
    out, sleeps = run_wait("[]", timeout=timeout)
    assert out["status"] == "timeout"
    assert sleeps == expected


def test_wait_never_sleeps_negative_when_clock_advances_between_reads():
    ticks = iter([0.0, 59.0, 61.0])
    sleeps = []
    shell = make_shell({REVIEWS: "[]", PULL: '{"head": {"sha": "new"}}'})
    out = cr.wait(
        7, "o/r", shell, timeout=60, sleep=sleeps.append, clock=lambda: next(ticks)
    )
    assert out["status"] == "timeout"
    assert sleeps == [1]


def test_wait_polls_once_more_at_the_deadline():
    out, sleeps = run_wait(["[]", "[]", json.dumps([review(2, "new")])], timeout=45)
    assert out["status"] == "reviewed"
    assert sleeps == [30, 15]


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (RuntimeError(f"x {TOKEN}"), "unavailable", 0),
        (KeyError(TOKEN), "failed", 1),
    ],
)
def test_main_prints_one_json_line(monkeypatch, capsys, error, status, code):
    monkeypatch.setattr(cr, "_default_run_shell", make_shell({PULL: error}))
    assert cr.main(["request", "--pr", "7", "--repo", "o/r"]) == code
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["status"] == status
    assert TOKEN not in lines[0]


def test_wait_defaults_to_900_seconds():
    now = [0.0]
    shell = make_shell({REVIEWS: "[]", PULL: '{"head": {"sha": "new"}}'})
    cr.wait(
        7,
        "o/r",
        shell,
        sleep=lambda s: now.__setitem__(0, now[0] + s),
        clock=lambda: now[0],
    )
    assert now[0] == 900


@pytest.mark.parametrize("timeout", ["nan", "inf"])
def test_main_rejects_non_finite_timeout(monkeypatch, timeout):
    monkeypatch.setattr(cr, "_default_run_shell", make_shell({}))
    argv = ["wait", "--pr", "7", "--repo", "o/r", "--timeout", timeout]
    with pytest.raises(SystemExit) as exc:
        cr.main(argv)
    assert exc.value.code == 2


def test_main_wait_prints_timeout(monkeypatch, capsys):
    shell = make_shell({REVIEWS: "[]", PULL: '{"head": {"sha": "new"}}'})
    monkeypatch.setattr(cr, "_default_run_shell", shell)
    assert cr.main(["wait", "--pr", "7", "--repo", "o/r", "--timeout", "0"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "timeout", "reason": None}


COMMENTS = "--paginate repos/o/r/pulls/7/comments"


def inline(id, review_id=3, line=5, body="text"):
    return {
        "id": id,
        "pull_request_review_id": review_id,
        "path": "a.py",
        "line": line,
        "original_line": 9,
        "body": body,
    }


def run_fetch(tmp_path, raw):
    out = tmp_path / "comments.json"
    result = cr.fetch(7, "o/r", 3, str(out), make_shell({COMMENTS: raw}))
    items = json.loads(out.read_text())
    assert result == {"status": "fetched", "count": len(items), "path": str(out)}
    return items


def test_fetch_keeps_only_this_review_across_pages(tmp_path):
    raw = json.dumps([inline(1), inline(2, review_id=99)]) + json.dumps(
        [inline(3, line=None)]
    )
    assert run_fetch(tmp_path, raw) == [
        {"id": 1, "path": "a.py", "line": 5, "body": "text"},
        {"id": 3, "path": "a.py", "line": 9, "body": "text"},
    ]


def test_fetch_file_level_comment_has_null_line(tmp_path):
    comment = {**inline(1, line=1), "original_line": 1, "subject_type": "file"}
    [item] = run_fetch(tmp_path, json.dumps([comment]))
    assert item["line"] is None


def test_fetch_no_comments(tmp_path):
    assert run_fetch(tmp_path, "[]") == []


def test_fetch_redacts_body(tmp_path):
    [item] = run_fetch(tmp_path, json.dumps([inline(1, body=f"leaked {TOKEN}")]))
    assert item["body"] == "leaked [REDACTED]"


def test_main_fetch_writes_file_and_prints_result(tmp_path, monkeypatch, capsys):
    shell = make_shell({COMMENTS: json.dumps([inline(1), inline(2, review_id=99)])})
    monkeypatch.setattr(cr, "_default_run_shell", shell)
    out = tmp_path / "comments.json"
    argv = ["fetch", "--pr", "7", "--repo", "o/r", "--review-id", "3"]
    assert cr.main([*argv, "--out", str(out)]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "fetched",
        "count": 1,
        "path": str(out),
    }
    assert [c["id"] for c in json.loads(out.read_text())] == [1]


def test_fetch_failure_exits_1_and_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        cr, "_default_run_shell", make_shell({COMMENTS: RuntimeError("HTTP 502")})
    )
    out = tmp_path / "comments.json"
    argv = ["fetch", "--pr", "7", "--repo", "o/r", "--review-id", "3"]
    assert cr.main([*argv, "--out", str(out)]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"
    assert not out.exists()
