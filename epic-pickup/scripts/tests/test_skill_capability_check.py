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

import os
import pathlib
import subprocess
import tempfile

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent / "skills" / "epic-pickup" / "SKILL.md"
).read_text()


def test_capability_check_probes_installed_ticket_pickup_directly() -> None:
    assert "--base <ref>" in SKILL_MD
    assert "gh issue develop" in SKILL_MD
    # The probe must run once, before Step 5's node loop -- not something
    # that could be reworded away without moving the marker text below it.
    step5_idx = SKILL_MD.index("## Step 5 — Loop over remaining nodes")
    probe_idx = SKILL_MD.index("ticket-pickup does not declare", step5_idx)
    loop_idx = SKILL_MD.index("next-node", step5_idx)
    assert step5_idx < probe_idx < loop_idx, (
        "capability-check halt message must appear between the Step 5 "
        "heading and the first next-node call, i.e. before the node loop"
    )


def test_capability_check_does_not_trust_version_string() -> None:
    """The probe must glob every cached ticket-pickup version rather than
    assuming its version segment matches epic-pickup's own -- that
    assumption is exactly the failure mode issue #462 describes."""
    assert "ticket-pickup/*/skills/ticket-pickup/SKILL.md" in SKILL_MD
    assert "sort -V" in SKILL_MD


def test_step5_creates_a_per_node_branch_before_invoking_ticket_pickup() -> None:
    """Issue #462: finishing-a-development-branch (invoked deep inside
    ticket-pickup) never creates a branch itself -- it only pushes whatever
    is already checked out. Without this, every node's commits land
    directly on <base> and the whole epic collapses onto one branch/PR.
    epic-pickup must create the node's own branch itself, after checking
    out <base> and before invoking ticket-pickup."""
    checkout_idx = SKILL_MD.index('git checkout "<base>"')
    develop_idx = SKILL_MD.index("gh issue develop", checkout_idx)
    invoke_idx = SKILL_MD.index("Skill: ticket-pickup:ticket-pickup")
    assert checkout_idx < develop_idx < invoke_idx, (
        "gh issue develop must run after checking out <base> and before "
        "invoking ticket-pickup"
    )
    assert '--base "<base>"' in SKILL_MD
    assert "--checkout" in SKILL_MD


def test_created_branch_name_is_validated_before_invoking_ticket_pickup() -> None:
    """Issue #462: gh issue develop's naming is an external convention this
    file assumes but does not control. Without a runtime check, a
    differently-named branch would be silently invoked against
    ticket-pickup, reproducing the stacking bug this fix exists to close.
    The case/esac guard must run after branch creation and before ticket-
    pickup is invoked, and must halt (with lock cleanup) on a mismatch."""
    develop_idx = SKILL_MD.index("gh issue develop")
    guard_idx = SKILL_MD.index("does not match the expected", develop_idx)
    invoke_idx = SKILL_MD.index("Skill: ticket-pickup:ticket-pickup")
    assert develop_idx < guard_idx < invoke_idx, (
        "the branch-name allowlist guard must run after branch creation and "
        "before invoking ticket-pickup"
    )
    assert "<N>-*)" in SKILL_MD


def _run_branch_guard(branch_name: str) -> int:
    """Extract the literal case/esac allowlist guard from SKILL.md and
    actually execute it via a real shell, standing in for the live
    `$(git branch --show-current)` call with a controlled value. This
    catches a broken pattern (e.g. a typo'd glob) that a string-presence
    assertion alone cannot -- see
    test_created_branch_name_is_validated_before_invoking_ticket_pickup,
    which only pins the guard's position, not its runtime behavior."""
    start_idx = SKILL_MD.index('case "$(git branch --show-current)" in')
    end_idx = SKILL_MD.index("esac", start_idx) + len("esac")
    snippet = SKILL_MD[start_idx:end_idx]
    script = snippet.replace("$(git branch --show-current)", '"$TEST_BRANCH"')
    script = script.replace("<N>", "462").replace("<epic>", "999")
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run(  # nosec B603 B607
            ["bash", "-c", script],
            cwd=tmp,
            env={**os.environ, "TEST_BRANCH": branch_name},
            capture_output=True,
            text=True,
        )
        return result.returncode


def test_branch_name_guard_halts_at_runtime_on_mismatch() -> None:
    """Issue #462 (adversarial-review follow-up): the guard's presence and
    ordering are pinned above, but neither check actually runs the case/esac
    logic. Extract it verbatim from SKILL.md and execute it against a
    conforming and a non-conforming branch name to pin the real halt
    behavior, not just the marker text."""
    assert _run_branch_guard("462-fix-something") == 0
    assert _run_branch_guard("totally-different-branch") == 1


def test_first_node_passes_origin_main_to_ticket_pickup() -> None:
    """Issue #507: resume-base returns bare `main` for the first node, and
    local `main` is stale in a worktree. The Skill invocation must hand
    ticket-pickup `origin/main`, never `--base <base>` verbatim."""
    invoke_idx = SKILL_MD.index("Skill: ticket-pickup:ticket-pickup")
    args_line = SKILL_MD[invoke_idx:].splitlines()[1]
    assert args_line == "Args: --ticket <N> --epic <epic> --base <ticket_base>"
    assert "`<ticket_base>` is `origin/main` when `<base>` is `main`" in SKILL_MD
