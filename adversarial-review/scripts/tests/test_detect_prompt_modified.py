import pathlib

from detect_prompt_modified import (
    AGENT_PROMPT_PATHS,
    DEFENSE_ANCHOR_PHRASES,
    detect_prompt_defense_missing,
    detect_prompt_modified,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]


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


def _with_anchors(name):
    return "...\n" + "\n".join(DEFENSE_ANCHOR_PHRASES[name]) + "\n..."


def test_defense_present_is_not_flagged():
    contents = {"security": _with_anchors("security")}
    assert (
        detect_prompt_defense_missing(["security"], DEFENSE_ANCHOR_PHRASES, contents)
        == []
    )


def test_only_checks_names_the_caller_says_were_modified():
    # architecture's anchor is absent from its content, but it wasn't in modified_names,
    # so it must not be reported.
    contents = {
        "security": _with_anchors("security"),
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


def test_multiple_missing_names_returned_sorted():
    contents = {"security": "nothing", "generalist": "nothing", "iac": "nothing"}
    assert detect_prompt_defense_missing(
        ["security", "iac", "generalist"], DEFENSE_ANCHOR_PHRASES, contents
    ) == ["generalist", "iac", "security"]


def test_unreadable_file_fails_closed():
    # Caller could not read the file (e.g. the diff renamed it away), so it
    # supplies no content for that name. Silence would be a fail-open in a
    # security check — the name must be reported as defense-missing.
    assert detect_prompt_defense_missing(["security"], DEFENSE_ANCHOR_PHRASES, {}) == [
        "security"
    ]


def test_meta_critic_escalation_section_is_separately_anchored():
    # Deleting the structural-escalation passage while leaving the self-review
    # sentence intact must still be reported: that passage is the only
    # non-self-report control in the design.
    self_review_only = DEFENSE_ANCHOR_PHRASES["meta_critic"][0]
    assert len(DEFENSE_ANCHOR_PHRASES["meta_critic"]) > 1
    assert detect_prompt_defense_missing(
        ["meta_critic"], DEFENSE_ANCHOR_PHRASES, {"meta_critic": self_review_only}
    ) == ["meta_critic"]


def test_anchor_phrases_present_verbatim_in_agent_files():
    # An anchor phrase that drifts out of byte-identity with its agent file
    # silently converts this check into a permanent false positive (or, after
    # a careless "fix", a permanent false negative). Pin it.
    for name, path in AGENT_PROMPT_PATHS.items():
        content = (REPO_ROOT / path).read_text(encoding="utf-8")
        for anchor in DEFENSE_ANCHOR_PHRASES[name]:
            assert anchor in content, f"{name}: anchor phrase not found in {path}"


def test_agent_prompt_paths_covers_every_agent_file():
    # An eighth agent prompt file added later must be registered here, or it
    # silently gets no prompt-content review mode — the exact failure mode
    # issue #302 was filed about.
    agents_dir = REPO_ROOT / "adversarial-review/agents"
    on_disk = {f"adversarial-review/agents/{p.name}" for p in agents_dir.glob("*.md")}
    assert on_disk == set(AGENT_PROMPT_PATHS.values())


def test_meta_critic_inline_path_table_matches_agent_prompt_paths():
    # meta-critic.md hand-duplicates the name->path map because the agent
    # receives bare names. A typo there yields a location.file that fails
    # Rule 18's exact-match precondition, mis-curating the critical escalation.
    content = (REPO_ROOT / AGENT_PROMPT_PATHS["meta_critic"]).read_text(
        encoding="utf-8"
    )
    for name, path in AGENT_PROMPT_PATHS.items():
        assert f"| `{name}` | `{path}` |" in content, f"{name} row missing or wrong"
