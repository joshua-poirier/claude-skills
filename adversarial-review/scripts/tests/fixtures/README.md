# Fixture corpus

Each subdirectory pins one reviewer pattern with a positive/negative diff pair:

    fixtures/<pattern-slug>/
      positive.diff   # a synthetic unified diff the reviewer MUST flag
      negative.diff   # a close variant the reviewer must NOT flag
      meta.json        # expected verdict + reviewer/category

`meta.json` shape:

    {
      "issue": 340,
      "reviewer": "reviewer-generalist",
      "root_cause_category": "correctness-logic-error",
      "pattern": "Windows CRLF Double-Translation on Text-Mode Writes",
      "positive": {"expect_finding": true, "finding_contains": ["newline", "CRLF"]},
      "negative": {"expect_finding": false}
    }

`positive.diff`/`negative.diff` are real unified-diff text (`diff --git a/... b/...`,
`---`/`+++`, `@@` hunks) — must parse via `normalize_diff.parse_diff`.

`root_cause_category` values must come from the controlled vocabulary in
`adversarial-review/references/reviewer-domains.md` — `test_fixture_corpus.py`
enforces this.

`test_fixture_corpus.py` validates structure deterministically (cheap, runs in CI).
`adversarial-review/skills/fixture-check/SKILL.md` actually dispatches each pair
through its named reviewer agent and checks the emitted findings — run this
on-demand (costs real model calls), not part of `make test`.

To add a new pattern: create the subdirectory, write both diffs so the *only*
material difference is the discriminator the reviewer's "Do NOT flag" guardrail
describes, fill in `meta.json`, then run `/fixture-check <pattern-slug>` to confirm
the reviewer's live output matches before committing.
