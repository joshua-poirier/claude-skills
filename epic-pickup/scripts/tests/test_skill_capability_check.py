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
    pathlib.Path(__file__).parent.parent.parent
    / "skills"
    / "epic-pickup"
    / "SKILL.md"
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
