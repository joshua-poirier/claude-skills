"""Structural regression guard for issue #462: epic-pickup must not trust
ticket-pickup's plugin.json version string to decide whether the installed
copy supports the --base <ref> flag epic-pickup depends on. This repo's
release automation (python-semantic-release, see pyproject.toml
[tool.semantic_release]) bumps every */.claude-plugin/plugin.json in
lockstep, so a flag added to ticket-pickup without an intervening release
leaves its version string unchanged whether or not the flag exists --
comparing version strings can never catch that class of skew. epic-pickup
must instead probe the installed ticket-pickup skill's own declared flags
directly. This test pins the probe's presence and its two load-bearing
properties (glob over every cached version, don't assume the version
segment matches epic-pickup's own) so a future edit can't silently regress
back to version-string trust."""

import pathlib

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent / "skills" / "epic-pickup" / "SKILL.md"
).read_text()

STEP5 = SKILL_MD.index("## Step 5 — Loop over remaining nodes")
INVOKE = "Skill: ticket-pickup:ticket-pickup"


def test_capability_probe_runs_before_the_node_loop() -> None:
    assert "--base <ref>" in SKILL_MD
    assert "#462" in SKILL_MD[STEP5:]
    probe_idx = SKILL_MD.index("epic_node.py capability", STEP5)
    loop_idx = SKILL_MD.index("next-node", STEP5)
    assert STEP5 < probe_idx < loop_idx


def test_skill_names_the_cached_version_glob() -> None:
    """Version ordering is covered by the capability tests in test_epic_node.py."""
    assert "ticket-pickup/*/skills/ticket-pickup/SKILL.md" in SKILL_MD


def test_step5_orders_prepare_invoke_confirm() -> None:
    prepare_idx = SKILL_MD.index("epic_node.py prepare", STEP5)
    invoke_idx = SKILL_MD.index(INVOKE, STEP5)
    confirm_idx = SKILL_MD.index("epic_node.py confirm", STEP5)
    assert prepare_idx < invoke_idx < confirm_idx


def test_first_node_passes_origin_main_to_ticket_pickup() -> None:
    """Issue #507: local `main` is stale in a worktree, so ticket-pickup must
    get `origin/main`, never `--base <base>` verbatim."""
    args_line = SKILL_MD[SKILL_MD.index(INVOKE) :].splitlines()[1].strip()
    assert args_line == "Args: --ticket <N> --epic <epic> --base <ticket_base>"
    assert "`<ticket_base>` is `origin/main` when `<base>` is `main`" in SKILL_MD


def test_skill_delegates_branch_creation_and_lock_to_epic_node() -> None:
    assert "gh issue develop" not in SKILL_MD
    for sub in ("lock", "unlock", "baseline"):
        assert f"epic_node.py {sub}" in SKILL_MD


def test_halt_reasons_are_mapped() -> None:
    for reason in (
        '"reason": "held"',
        '"reason": "mkdir-failed"',
        "`not-found`",
        "`no-base-flag`",
        "`no-run-json`: `node #<N> did not produce a readable run.json",
        "`node-failed`: `node #<N> failed (phase6=<phase6>, "
        "loop_review.outcome=<loop_outcome>)`",
        "`unresolved-branch-or-pr`: `node #<N> succeeded but its branch/PR could "
        "not be resolved (branch=<branch>, pr_url=<pr_url>)`",
        "`mark-complete-failed`: `node #<N> succeeded but epic_state.py "
        "mark-complete failed to record it`",
        " Resuming later relies on ticket-pickup's own resume detection",
        "leading `Halt: ` and trailing `.` removed",
    ):
        assert reason in SKILL_MD, reason
