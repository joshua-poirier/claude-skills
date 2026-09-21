# Fixture corpus

Each subdirectory pins one reviewer pattern with a positive/negative plan pair:

    fixtures/<pattern-slug>/
      positive-plan.md   # a synthetic plan the reviewer MUST flag
      negative-plan.md   # a close variant the reviewer must NOT flag
      meta.json           # expected finding + reviewer/category

`meta.json` shape:

    {
      "issue": 393,
      "reviewer": "reviewer-completeness",
      "root_cause_category": "completeness-missing-rollback",
      "pattern": "Destructive Migration With No Rollback Step",
      "positive": {"expect_finding": true, "finding_contains": ["rollback"]},
      "negative": {"expect_finding": false}
    }

Unlike `adversarial-review`'s diff-based fixtures, these are whole plan documents
(markdown text, not unified diffs) — plan-review operates on prose, not a diff.

`sample-reviewer-output.json` (one shared file, not one per fixture) is a
worked example of a full §1-conformant reviewer payload — showing what a real
`{reviewer, issues, prior_issue_actions}` response looks like end-to-end,
which `meta.json`'s short `expect_finding`/`finding_contains` summary does not
capture. It shows `reviewer-completeness`'s output for the
`missing-rollback/positive-plan.md` fixture.

`root_cause_category` values must come from the controlled vocabulary in
`adversarial-plan-review/references/reviewer-domains.md` —
`test_fixture_corpus.py` enforces this.

`test_fixture_corpus.py` validates structure only (cheap, deterministic, runs in
CI): required files present, `meta.json` keys present, `reviewer` is one of the
five Phase-2 specialists, `root_cause_category` is in the controlled vocabulary,
and the positive/negative plans actually differ. It does **not** dispatch a live
agent against these fixtures — there is no `adversarial-plan-review` equivalent
of `adversarial-review`'s `fixture-check` skill. Add one only if this corpus
grows enough that structural validation alone stops giving useful confidence
(YAGNI — not needed for the two seed fixtures here).

To add a new pattern: create the subdirectory, write both plans so the *only*
material difference is the discriminator the reviewer's "Do NOT report" scope
section describes, fill in `meta.json`, and confirm `pytest` passes before
committing.
