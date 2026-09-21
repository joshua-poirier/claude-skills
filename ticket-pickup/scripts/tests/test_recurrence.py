import json

import pytest
import recurrence
from recurrence import MARKER, count_recurrences, decide_action, own_comment_bodies


def test_count_recurrences_counts_only_marked_comments() -> None:
    bodies = [
        "just a regular comment",
        f"{MARKER}\nRecurrence detected.\n- PR: https://x/1",
        f"{MARKER}\nRecurrence detected.\n- PR: https://x/2",
    ]
    assert count_recurrences(bodies) == 2


def test_count_recurrences_empty_list_is_zero() -> None:
    assert count_recurrences([]) == 0


def test_open_issue_first_recurrence_is_none() -> None:
    assert (
        decide_action(new_count=1, is_closed=False, has_decline_label=False) == "none"
    )


def test_open_issue_second_recurrence_promotes_high() -> None:
    assert (
        decide_action(new_count=2, is_closed=False, has_decline_label=False)
        == "promote-high"
    )


def test_open_issue_beyond_second_recurrence_stays_promote_high() -> None:
    """No further escalation past high (no auto-promotion to critical, per
    the ticket's explicit out-of-scope)."""
    assert (
        decide_action(new_count=5, is_closed=False, has_decline_label=False)
        == "promote-high"
    )


def test_closed_wontfix_first_recurrence_stays_closed() -> None:
    assert decide_action(new_count=1, is_closed=True, has_decline_label=True) == "none"


def test_closed_duplicate_second_recurrence_reopens_at_medium() -> None:
    assert (
        decide_action(new_count=2, is_closed=True, has_decline_label=True)
        == "reopen-medium"
    )


def test_closed_without_decline_label_does_not_reopen() -> None:
    """A closed issue that isn't wontfix/duplicate (e.g. closed as
    completed) is out of scope for reopening — the ticket's reopen rule is
    specific to the decline labels."""
    assert decide_action(new_count=2, is_closed=True, has_decline_label=False) == "none"


def test_own_comment_bodies_filters_by_author_login() -> None:
    comments = [
        {"body": f"{MARKER}\nfrom the bot", "author": {"login": "ticket-pickup-bot"}},
        {
            "body": f"{MARKER}\nspoofed by a third party",
            "author": {"login": "some-rando"},
        },
    ]
    assert own_comment_bodies(comments, "ticket-pickup-bot") == [
        f"{MARKER}\nfrom the bot"
    ]


def test_own_comment_bodies_missing_author_is_excluded() -> None:
    comments = [{"body": f"{MARKER}\nno author field at all"}]
    assert own_comment_bodies(comments, "ticket-pickup-bot") == []


def test_own_comment_bodies_null_author_is_excluded() -> None:
    """GitHub returns author: null (not a missing key) for comments from
    deleted/removed accounts."""
    comments = [{"body": f"{MARKER}\ndeleted account", "author": None}]
    assert own_comment_bodies(comments, "ticket-pickup-bot") == []


def test_build_comment_body_includes_marker_and_fields() -> None:
    body = recurrence.build_comment_body(
        pr_url="https://github.com/x/y/pull/1",
        source_url="https://github.com/x/y/pull/1#comment-1",
        date="2026-09-20",
    )
    assert MARKER in body
    assert "https://github.com/x/y/pull/1" in body
    assert "https://github.com/x/y/pull/1#comment-1" in body
    assert "2026-09-20" in body


def test_record_recurrence_open_second_match_promotes(tmp_path) -> None:
    calls = []

    def fake_run_shell(cmd: list[str]) -> str:
        calls.append(cmd)
        if cmd[:3] == ["gh", "issue", "view"]:
            return json.dumps(
                {
                    "state": "OPEN",
                    "labels": [{"name": "priority: medium"}],
                    "comments": [
                        {
                            "body": f"{MARKER}\nfirst recurrence",
                            "author": {"login": "ticket-pickup-bot"},
                        }
                    ],
                }
            )
        if cmd[:2] == ["gh", "api"]:
            return "ticket-pickup-bot\n"
        return ""

    result = recurrence.record_recurrence(
        issue=42,
        repo="Lubricate-AI/claude-skills",
        pr_url="https://github.com/x/y/pull/9",
        source_url="https://github.com/x/y/pull/9#comment-1",
        date="2026-09-20",
        tmp_dir=str(tmp_path),
        run_shell=fake_run_shell,
    )
    assert result == {"issue": 42, "recurrence_count": 2, "action": "promote-high"}
    assert [
        "gh",
        "issue",
        "edit",
        "42",
        "--repo",
        "Lubricate-AI/claude-skills",
        "--remove-label",
        "priority: medium",
        "--add-label",
        "priority: high",
    ] in calls


def test_record_recurrence_spoofed_comment_does_not_count(tmp_path) -> None:
    """A marker-containing comment authored by someone other than the tool's
    own gh identity must not count toward recurrence — otherwise a
    third-party commenter on a public issue tracker could spoof a promotion
    or reopen by copying the marker text into their own comment."""
    calls = []

    def fake_run_shell(cmd: list[str]) -> str:
        calls.append(cmd)
        if cmd[:3] == ["gh", "issue", "view"]:
            return json.dumps(
                {
                    "state": "OPEN",
                    "labels": [{"name": "priority: medium"}],
                    "comments": [
                        {
                            "body": f"{MARKER}\nspoofed by a third party",
                            "author": {"login": "some-rando"},
                        }
                    ],
                }
            )
        if cmd[:2] == ["gh", "api"]:
            return "ticket-pickup-bot\n"
        return ""

    result = recurrence.record_recurrence(
        issue=44,
        repo="Lubricate-AI/claude-skills",
        pr_url="https://github.com/x/y/pull/9",
        source_url="https://github.com/x/y/pull/9#comment-1",
        date="2026-09-20",
        tmp_dir=str(tmp_path),
        run_shell=fake_run_shell,
    )
    assert result == {"issue": 44, "recurrence_count": 1, "action": "none"}
    assert not any(c[:3] == ["gh", "issue", "edit"] for c in calls)


def test_record_recurrence_closed_duplicate_second_match_reopens(tmp_path) -> None:
    calls = []

    def fake_run_shell(cmd: list[str]) -> str:
        calls.append(cmd)
        if cmd[:3] == ["gh", "issue", "view"]:
            return json.dumps(
                {
                    "state": "CLOSED",
                    "labels": [{"name": "duplicate"}],
                    "comments": [
                        {
                            "body": f"{MARKER}\nfirst recurrence",
                            "author": {"login": "ticket-pickup-bot"},
                        }
                    ],
                }
            )
        if cmd[:2] == ["gh", "api"]:
            return "ticket-pickup-bot\n"
        return ""

    result = recurrence.record_recurrence(
        issue=7,
        repo="Lubricate-AI/claude-skills",
        pr_url="https://github.com/x/y/pull/9",
        source_url="https://github.com/x/y/pull/9#comment-1",
        date="2026-09-20",
        tmp_dir=str(tmp_path),
        run_shell=fake_run_shell,
    )
    assert result == {"issue": 7, "recurrence_count": 2, "action": "reopen-medium"}
    # The two mutations that *are* the point of this branch — without these
    # assertions, deleting either call leaves the suite green.
    assert [
        "gh",
        "issue",
        "comment",
        "7",
        "--repo",
        "Lubricate-AI/claude-skills",
        "--body-file",
        str(tmp_path / "recurrence-comment-7.md"),
    ] in calls
    reopen = ["gh", "issue", "reopen", "7", "--repo", "Lubricate-AI/claude-skills"]
    assert reopen in calls
    # Reopen must precede the label edit. The two calls have no transaction
    # between them and SKILL.md forbids an automatic retry, so the reverse
    # order can strand the issue CLOSED with its decline label already
    # stripped — the state record_recurrence itself treats as permanently out
    # of scope, making the gap unrecordable forever.
    edits = [i for i, c in enumerate(calls) if c[:3] == ["gh", "issue", "edit"]]
    assert calls.index(reopen) < min(edits)
    # An open issue still labelled `duplicate` is self-contradicting and drops
    # out of the open-work queries that reopening exists to put it back into.
    assert [
        "gh",
        "issue",
        "edit",
        "7",
        "--repo",
        "Lubricate-AI/claude-skills",
        "--remove-label",
        "duplicate",
        "--add-label",
        "priority: medium",
    ] in calls


def test_open_issue_already_at_high_or_critical_is_left_alone() -> None:
    """Promotion only ever raises priority. Swapping a human-set
    priority: critical for priority: high would be a silent demotion of a
    deliberate escalation, and re-adding priority: high to an issue that
    already has it is pure churn."""
    for priority in ("priority: high", "priority: critical"):
        assert (
            decide_action(
                new_count=2,
                is_closed=False,
                has_decline_label=False,
                current_priority=priority,
            )
            == "none"
        )
    assert (
        decide_action(
            new_count=2,
            is_closed=False,
            has_decline_label=False,
            current_priority="priority: low",
        )
        == "promote-high"
    )


def test_record_recurrence_open_critical_priority_is_not_demoted(tmp_path) -> None:
    """An open issue a human triaged to priority: critical must keep it — the
    recurrence must still be recorded as a comment, but no label edit fires."""
    calls = []

    def fake_run_shell(cmd: list[str]) -> str:
        calls.append(cmd)
        if cmd[:3] == ["gh", "issue", "view"]:
            return json.dumps(
                {
                    "state": "OPEN",
                    "labels": [{"name": "priority: critical"}],
                    "comments": [
                        {
                            "body": f"{MARKER}\nfirst recurrence",
                            "author": {"login": "ticket-pickup-bot"},
                        }
                    ],
                }
            )
        if cmd[:2] == ["gh", "api"]:
            return "ticket-pickup-bot\n"
        return ""

    result = recurrence.record_recurrence(
        issue=43,
        repo="Lubricate-AI/claude-skills",
        pr_url="https://github.com/x/y/pull/9",
        source_url="https://github.com/x/y/pull/9#comment-1",
        date="2026-09-20",
        tmp_dir=str(tmp_path),
        run_shell=fake_run_shell,
    )
    assert result == {"issue": 43, "recurrence_count": 2, "action": "none"}
    assert not any(c[:3] == ["gh", "issue", "edit"] for c in calls)
    assert any(c[:3] == ["gh", "issue", "comment"] for c in calls)


def test_record_recurrence_closed_low_priority_reopen_swaps_correct_label(
    tmp_path,
) -> None:
    """A closed wontfix/duplicate issue that's already priority: low must
    not reopen carrying both priority: low and priority: medium."""
    calls = []

    def fake_run_shell(cmd: list[str]) -> str:
        calls.append(cmd)
        if cmd[:3] == ["gh", "issue", "view"]:
            return json.dumps(
                {
                    "state": "CLOSED",
                    "labels": [{"name": "duplicate"}, {"name": "priority: low"}],
                    "comments": [
                        {
                            "body": f"{MARKER}\nfirst recurrence",
                            "author": {"login": "ticket-pickup-bot"},
                        }
                    ],
                }
            )
        if cmd[:2] == ["gh", "api"]:
            return "ticket-pickup-bot\n"
        return ""

    recurrence.record_recurrence(
        issue=8,
        repo="Lubricate-AI/claude-skills",
        pr_url="https://github.com/x/y/pull/9",
        source_url="https://github.com/x/y/pull/9#comment-1",
        date="2026-09-20",
        tmp_dir=str(tmp_path),
        run_shell=fake_run_shell,
    )
    assert [
        "gh",
        "issue",
        "edit",
        "8",
        "--repo",
        "Lubricate-AI/claude-skills",
        "--remove-label",
        "priority: low",
        "--remove-label",
        "duplicate",
        "--add-label",
        "priority: medium",
    ] in calls


def test_record_recurrence_reopen_does_not_demote_critical_priority(tmp_path) -> None:
    """The "never lower a human-set priority" rule applies to the reopen path
    too, where the drop is worse than on the promote path (critical -> medium).
    The issue must still be reopened and still shed its decline label — only
    the priority swap is suppressed."""
    calls = []

    def fake_run_shell(cmd: list[str]) -> str:
        calls.append(cmd)
        if cmd[:3] == ["gh", "issue", "view"]:
            return json.dumps(
                {
                    "state": "CLOSED",
                    "labels": [{"name": "wontfix"}, {"name": "priority: critical"}],
                    "comments": [
                        {
                            "body": f"{MARKER}\nfirst recurrence",
                            "author": {"login": "ticket-pickup-bot"},
                        }
                    ],
                }
            )
        if cmd[:2] == ["gh", "api"]:
            return "ticket-pickup-bot\n"
        return ""

    recurrence.record_recurrence(
        issue=11,
        repo="Lubricate-AI/claude-skills",
        pr_url="https://github.com/x/y/pull/9",
        source_url="https://github.com/x/y/pull/9#comment-1",
        date="2026-09-20",
        tmp_dir=str(tmp_path),
        run_shell=fake_run_shell,
    )
    assert [
        "gh",
        "issue",
        "edit",
        "11",
        "--repo",
        "Lubricate-AI/claude-skills",
        "--remove-label",
        "wontfix",
    ] in calls
    reopen = ["gh", "issue", "reopen", "11", "--repo", "Lubricate-AI/claude-skills"]
    assert reopen in calls
    assert not any("priority: medium" in c for c in calls)
    assert not any("priority: critical" in c for c in calls)


def test_record_recurrence_closed_without_decline_label_makes_no_mutation_calls(
    tmp_path,
) -> None:
    """Closed-as-completed (no wontfix/duplicate) must short-circuit before
    posting a comment or editing any label — enforced in code, not just in
    SKILL.md's branching prose."""
    calls = []

    def fake_run_shell(cmd: list[str]) -> str:
        calls.append(cmd)
        if cmd[:3] == ["gh", "issue", "view"]:
            return json.dumps({"state": "CLOSED", "labels": [], "comments": []})
        return ""

    result = recurrence.record_recurrence(
        issue=9,
        repo="Lubricate-AI/claude-skills",
        pr_url="https://github.com/x/y/pull/9",
        source_url="https://github.com/x/y/pull/9#comment-1",
        date="2026-09-20",
        tmp_dir=str(tmp_path),
        run_shell=fake_run_shell,
    )
    assert result == {"issue": 9, "recurrence_count": 0, "action": "none"}
    assert calls == [
        [
            "gh",
            "issue",
            "view",
            "9",
            "--repo",
            "Lubricate-AI/claude-skills",
            "--json",
            "state,labels,comments",
        ]
    ]


def test_record_recurrence_refuses_to_write_through_a_symlink(tmp_path) -> None:
    """A symlink pre-planted at the predictable comment-file path must not be
    followed -- O_NOFOLLOW turns it into an OSError instead of truncating
    whatever the link points at. Mirrors breakdown.py's identical guard and
    its test_create_issue_refuses_to_write_through_a_symlink."""
    target = tmp_path / "victim.txt"
    target.write_text("do not clobber me")
    (tmp_path / "recurrence-comment-10.md").symlink_to(target)

    def fake_run_shell(cmd: list[str]) -> str:
        if cmd[:3] == ["gh", "issue", "view"]:
            return json.dumps(
                {
                    "state": "OPEN",
                    "labels": [],
                    "comments": [],
                }
            )
        if cmd[:2] == ["gh", "api"]:
            return "ticket-pickup-bot\n"
        return ""

    with pytest.raises(OSError):
        recurrence.record_recurrence(
            issue=10,
            repo="Lubricate-AI/claude-skills",
            pr_url="https://github.com/x/y/pull/9",
            source_url="https://github.com/x/y/pull/9#comment-1",
            date="2026-09-20",
            tmp_dir=str(tmp_path),
            run_shell=fake_run_shell,
        )
    assert target.read_text() == "do not clobber me"
