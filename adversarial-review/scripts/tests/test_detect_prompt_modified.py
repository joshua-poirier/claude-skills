from detect_prompt_modified import (
    AGENT_PROMPT_PATHS,
    DEFENSE_ANCHOR_PHRASES,
    detect_prompt_defense_missing,
    detect_prompt_modified,
)


def _payload(files):
    return {"base_ref": "origin/main", "round": 1, "files": files}


def _file(path, side="new", renamed_from=None):
    return {
        "path": path,
        "side": side,
        "hunks": [{"start_line": 1, "end_line": 1, "content": ["line"]}]
        if side == "new"
        else [],
        "renamed_from": renamed_from,
    }


def test_each_agent_prompt_detected_individually():
    for name, path in AGENT_PROMPT_PATHS.items():
        assert detect_prompt_modified(_payload([_file(path)]), AGENT_PROMPT_PATHS) == [
            name
        ]


def test_multiple_agent_prompts_in_one_diff_sorted():
    files = [_file(AGENT_PROMPT_PATHS["security"]), _file(AGENT_PROMPT_PATHS["iac"])]
    assert detect_prompt_modified(_payload(files), AGENT_PROMPT_PATHS) == [
        "iac",
        "security",
    ]


def test_sibling_iac_ci_and_iac_do_not_cross_match():
    files = [_file(AGENT_PROMPT_PATHS["iac_ci"])]
    assert detect_prompt_modified(_payload(files), AGENT_PROMPT_PATHS) == ["iac_ci"]


def test_non_agent_file_not_detected():
    files = [_file("src/main.py")]
    assert detect_prompt_modified(_payload(files), AGENT_PROMPT_PATHS) == []


def test_deletion_not_detected():
    files = [_file(AGENT_PROMPT_PATHS["meta_critic"], side="old")]
    assert detect_prompt_modified(_payload(files), AGENT_PROMPT_PATHS) == []


def test_rename_detected():
    files = [
        _file(
            "adversarial-review/agents/post-apply-generalist-renamed.md",
            renamed_from=AGENT_PROMPT_PATHS["post_apply_generalist"],
        )
    ]
    assert detect_prompt_modified(_payload(files), AGENT_PROMPT_PATHS) == [
        "post_apply_generalist"
    ]


def test_path_and_renamed_from_can_match_different_names_independently():
    # A single file entry where path matches one name and renamed_from matches
    # a different name — both should be detected (not elif-shadowed).
    files = [
        _file(AGENT_PROMPT_PATHS["security"], renamed_from=AGENT_PROMPT_PATHS["iac"])
    ]
    assert detect_prompt_modified(_payload(files), AGENT_PROMPT_PATHS) == [
        "iac",
        "security",
    ]


def test_caller_supplied_subset_map():
    # Phase C4's use case: caller passes only the one name it cares about.
    subset = {"post_apply_generalist": AGENT_PROMPT_PATHS["post_apply_generalist"]}
    files = [
        _file(AGENT_PROMPT_PATHS["post_apply_generalist"]),
        _file(AGENT_PROMPT_PATHS["iac"]),
    ]
    assert detect_prompt_modified(_payload(files), subset) == ["post_apply_generalist"]


def test_defense_missing_when_anchor_phrase_absent():
    contents = {"security": "some prompt text with no self-defense line at all"}
    assert detect_prompt_defense_missing(
        ["security"], DEFENSE_ANCHOR_PHRASES, contents
    ) == ["security"]


def test_defense_present_is_not_flagged():
    contents = {"security": f"...\n{DEFENSE_ANCHOR_PHRASES['security']}\n..."}
    assert (
        detect_prompt_defense_missing(["security"], DEFENSE_ANCHOR_PHRASES, contents)
        == []
    )


def test_only_checks_names_the_caller_says_were_modified():
    # architecture's anchor is absent from its content, but it wasn't in modified_names,
    # so it must not be reported.
    contents = {
        "security": DEFENSE_ANCHOR_PHRASES["security"],
        "architecture": "no anchor here",
    }
    assert (
        detect_prompt_defense_missing(["security"], DEFENSE_ANCHOR_PHRASES, contents)
        == []
    )


def test_name_with_no_known_anchor_phrase_is_skipped_not_crashed():
    assert (
        detect_prompt_defense_missing(["not_a_real_name"], DEFENSE_ANCHOR_PHRASES, {})
        == []
    )
