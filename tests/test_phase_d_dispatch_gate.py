"""Content guard for Phase D's tightened generalist dispatch gate.

Issue #179 / SI-4, epic #174.

Phase D previously added `generalist` to its per-round dispatch set
unconditionally whenever the implementer touched any file at all — the only
Phase D reviewer with no materiality check, unlike security/architecture/
iac/iac_ci which all gate on path/content pattern matches. SI-1 (issue #176)
found Phase D's aggregate hit rate across all reviewers was only 13% of
eligible runs, with no per-reviewer breakdown available. This test pins:

  1. Phase D's generalist rule now gates on the *same* `review.
     force_round_min_new_lines` threshold already used by the existing
     "new-code" forced-round gate (default 50) — no second, driftable
     config key.
  2. Generalist retains an own-prompt-path escape hatch (mirroring the other
     four Phase D reviewers) so a self-edit to `reviewer-generalist.md`
     still always triggers Phase D regardless of diff size — this matters
     because Phase D's meta-critic step also re-checks prompt-injection
     self-defense anchor phrases on the round's diff.
  3. Phase D's generalist model pin stays `sonnet` (not downgraded to
     `haiku`) — SI-1 has no per-reviewer regression-catch data to justify
     weakening the one reviewer this pin exists to protect, and the
     ticket's acceptance criteria explicitly requires no increase in
     escaped fix-induced regressions.
  4. Phase D's meta-critic is documented as already running on `sonnet`
     (landed via SI-2 / PR #348), with an explicit note tying that fact to
     this ticket for traceability.

A future edit that reverts any of these silently regresses the SI-4 cost
win or reopens the prompt-self-edit coverage gap; this test catches it in CI.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PHASE_D_REFERENCE = (
    REPO_ROOT / "adversarial-review" / "references" / "controller-phase-d.md"
)


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def _generalist_bullet(text: str) -> str:
    """The single D3 bullet line governing generalist's Phase D dispatch —
    narrower than the whole D3 section, so an assertion anchored here can't be
    satisfied by the separate explanatory paragraph that follows the bullet
    list (that paragraph independently mentions force_round_min_new_lines and
    reviewer-generalist.md, which would let a reverted bullet still pass a
    section-wide substring check)."""
    d3 = text.split("**D3:")[1].split("**D4:")[0]
    start = d3.index("- `generalist`:")
    end = d3.index("\n     - `security`:")
    return d3[start:end]


def test_phase_d_generalist_rule_gates_on_force_round_min_new_lines() -> None:
    bullet = _generalist_bullet(_read(PHASE_D_REFERENCE))
    assert "force_round_min_new_lines" in bullet, (
        "Phase D's D3 generalist dispatch rule must gate on "
        "review.force_round_min_new_lines (issue #179 / SI-4)"
    )
    assert "any changed file → always add" not in bullet, (
        "Phase D's D3 generalist bullet must not regress to unconditional "
        "dispatch on any changed file (issue #179 / SI-4)"
    )


def test_phase_d_generalist_rule_keeps_own_path_escape_hatch() -> None:
    bullet = _generalist_bullet(_read(PHASE_D_REFERENCE))
    assert "reviewer-generalist.md" in bullet, (
        "Phase D's generalist rule must keep an own-prompt-path escape hatch "
        "so a self-edit to reviewer-generalist.md always triggers Phase D "
        "regardless of diff size (issue #179 / SI-4)"
    )


def test_phase_d_generalist_model_pin_stays_sonnet() -> None:
    text = _read(PHASE_D_REFERENCE)
    model_section = text.split("**Model selection for Phase D:**")[1].split(
        "**Per-reviewer error handling"
    )[0]
    assert (
        '`resolve_model(config["models"], "generalist", max(N, 2))`' in model_section
    ), (
        "Phase D's generalist model pin must remain sonnet-tier "
        "(max(N, 2)) — issue #179 / SI-4 reconsidered and kept it; see the "
        "SI-4 reasoning note that must accompany this pin"
    )
    assert "SI-4" in model_section or "#179" in model_section, (
        "Phase D's Model selection section must document the SI-4 "
        "reconsideration decision to keep sonnet (issue #179)"
    )


def test_phase_d_meta_critic_sonnet_traced_to_si4() -> None:
    text = _read(PHASE_D_REFERENCE)
    d5_section = text.split("**D5:")[1].split("**D6:")[0]
    assert "SI-4" in d5_section or "#179" in d5_section, (
        "Phase D's D5 meta-critic dispatch must note that it already runs "
        "on sonnet via SI-2, traced to issue #179's own acceptance "
        "criterion"
    )
