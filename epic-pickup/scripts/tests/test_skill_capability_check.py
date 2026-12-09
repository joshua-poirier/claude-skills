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

import inspect
import pathlib

import epic_node
import epic_runner

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent / "skills" / "epic-pickup" / "SKILL.md"
).read_text()
LOOP = inspect.getsource(epic_runner._loop)
RUNNER = inspect.getsource(epic_runner)
NODE = inspect.getsource(epic_node)


def test_capability_probe_runs_before_the_node_loop() -> None:
    assert "--base <ref>" in inspect.getsource(epic_node.capability)
    assert "epic_node.capability(" in inspect.getsource(epic_runner._pickup_runner)
    assert LOOP.index("_pickup_runner(") < LOOP.index(
        "while (node := epic_state.next_node("
    )


def test_skill_names_the_cached_version_glob() -> None:
    """Version ordering is covered by the capability tests in test_epic_node.py."""
    assert epic_runner._SKILL_GLOB.endswith(
        "ticket-pickup/*/skills/ticket-pickup/SKILL.md"
    )


def test_step5_orders_prepare_invoke_confirm() -> None:
    prepare_idx = LOOP.index("epic_node.prepare(")
    invoke_idx = LOOP.index("deps.launch(argv, timeout_s")
    confirm_idx = LOOP.index("epic_node.confirm(")
    assert prepare_idx < invoke_idx < confirm_idx


def test_first_node_passes_origin_main_to_ticket_pickup() -> None:
    """Issue #507: local `main` is stale in a worktree, so ticket-pickup must
    get `origin/main` via prepare's ticket_base, never the bare base. The
    behaviour is covered by test_fresh_run_completes_all_nodes."""
    assert '"--base", prep["ticket_base"]' in LOOP


def test_skill_delegates_branch_creation_and_lock_to_epic_node() -> None:
    assert "gh issue develop" not in SKILL_MD
    for sub in ("lock", "capability", "prepare", "baseline", "confirm", "unlock"):
        assert f"epic_node.{sub}(" in RUNNER, sub


def test_halt_reasons_are_mapped() -> None:
    for reason in (
        "held",
        "mkdir-failed",
        "not-found",
        "no-base-flag",
        "no-run-json",
        "node-failed",
        "unresolved-branch-or-pr",
        "mark-complete-failed",
    ):
        assert f'"{reason}"' in NODE, reason
    assert "confirm:" in LOOP
