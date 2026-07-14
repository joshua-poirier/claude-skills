from detect_skill_references import detect_skill_references


def _payload(files):
    return {"base_ref": "origin/main", "round": 1, "files": files}


def _file(path, hunk_lines, side="new"):
    return {
        "path": path,
        "side": side,
        "hunks": [
            {
                "start_line": 1,
                "end_line": max(1, len(hunk_lines)),
                "content": hunk_lines,
            }
        ],
        "renamed_from": None,
    }


SKILL_MAP = {
    "review-loop-controller": "adversarial-review/skills/review-loop-controller/SKILL.md",  # noqa: E501
    "implement-review": "adversarial-review/skills/implement-review/SKILL.md",
    "context-builder": "adversarial-review/skills/context-builder/SKILL.md",
}


def test_reference_to_other_skill_detected():
    payload = _payload(
        [
            _file(
                "adversarial-review/skills/review-loop-controller/SKILL.md",
                [
                    "a forced round has no open issues, so the next `implement-review` pass makes no changes"  # noqa: E501
                ],
            )
        ]
    )
    assert detect_skill_references(payload, SKILL_MAP) == ["implement-review"]


def test_self_reference_excluded():
    payload = _payload(
        [
            _file(
                "adversarial-review/skills/review-loop-controller/SKILL.md",
                ["invoked once per round by `review-loop-controller`"],
            )
        ]
    )
    assert detect_skill_references(payload, SKILL_MAP) == []


def test_unknown_backtick_token_ignored():
    payload = _payload(
        [
            _file(
                "adversarial-review/skills/review-loop-controller/SKILL.md",
                ["run `pytest` before committing"],
            )
        ]
    )
    assert detect_skill_references(payload, SKILL_MAP) == []


def test_non_skill_file_ignored():
    payload = _payload(
        [
            _file(
                "adversarial-review/agents/reviewer-generalist.md",
                ["see `implement-review` for details"],
            )
        ]
    )
    assert detect_skill_references(payload, SKILL_MAP) == []


def test_old_side_lines_ignored():
    payload = _payload(
        [
            _file(
                "adversarial-review/skills/review-loop-controller/SKILL.md",
                ["calls `implement-review` directly"],
                side="old",
            )
        ]
    )
    assert detect_skill_references(payload, SKILL_MAP) == []


def test_dedup_and_sort_across_multiple_files():
    payload = _payload(
        [
            _file(
                "adversarial-review/skills/review-loop-controller/SKILL.md",
                ["invokes `context-builder` then `implement-review`"],
            ),
            _file(
                "adversarial-review/skills/implement-review/SKILL.md",
                ["reads output from `context-builder` again"],
            ),
        ]
    )
    assert detect_skill_references(payload, SKILL_MAP) == [
        "context-builder",
        "implement-review",
    ]
