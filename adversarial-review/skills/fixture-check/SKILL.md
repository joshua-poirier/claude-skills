---
name: fixture-check
description: Run one or all adversarial-review fixture pairs live against their reviewer agent and report pass/fail.
---

# Fixture Check

On-demand verification that reviewer prompts still produce the expected verdict on
each fixture in `adversarial-review/scripts/tests/fixtures/`. Not CI-gated — this
calls a live model per fixture per side (positive + negative), which costs real
tokens and is non-deterministic, unlike `test_fixture_corpus.py`.

**Note on `meta.json`'s `root_cause_category`:** reviewer agents do NOT emit
`root_cause_category` in their raw §1 output — that field is assigned only by the
meta-critic (§2 of `output-schema.md`), which this skill does not dispatch (it
pins one reviewer's raw behavior, not the full curation pipeline). `meta.json`'s
`root_cause_category` is consumed only by `test_fixture_corpus.py`'s structural
check (Task 4); live scoring below matches on location and `finding_contains`
instead.

**Usage:** `/fixture-check` (all fixtures) or `/fixture-check <pattern-slug>` (one).

## Steps

For each fixture directory to check:

1. Read `meta.json`. Note `reviewer` (e.g. `reviewer-generalist` — matches the
   agent filename stem), `pattern`, and the `positive`/`negative` expectations
   (`finding_contains` if set).
2. For each of `positive.diff` and `negative.diff`:
   a. Run `python3 -c "from normalize_diff import parse_diff; import json,sys; print(json.dumps(parse_diff(open(sys.argv[1]).read(), 'origin/main', 1)))" <diff-path>`
      from `adversarial-review/scripts/` to get the `DiffPayload` JSON.
   b. Read `adversarial-review/agents/<reviewer>.md` and strip the initial YAML
      frontmatter, per review-loop-controller's "Dispatch mechanics" step 2.
   c. Dispatch via the Agent tool: `subagent_type="general-purpose"`,
      `model=resolve_model(reviewer.removeprefix("reviewer-").replace("-", "_"), 1)`
      (always the round-1 tier — `haiku` by default — mirroring how Phase C4
      dispatches `post-apply-generalist`, for a cheap and reproducible check;
      strip the `reviewer-` prefix and normalize remaining hyphens to
      underscores since `resolve_model`'s config keys use the short snake_case
      form — `generalist`/`security`/`architecture`/`iac`/`iac_ci` — and the
      agent filename for the last one, `reviewer-iac-ci.md`, uses a hyphen
      where the config key uses an underscore, per review-loop-controller's
      pre-flight step 5 note on that filename/config-key convention),
      prompt = stripped agent text + the input envelope `{"diff": <DiffPayload>, "round": 1}`
      (the shape `reviewer-generalist.md`'s `## Input` documents — NOT a bare
      `DiffPayload`; all of that section's other fields are optional and are
      correctly omitted here since fixture-check doesn't run context-builder),
      `run_in_background=false` (fixture-check waits for each result before
      scoring it — unlike the controller's parallel main-round fan-out, this is a
      serial one-fixture-at-a-time check).
      If the reviewer returns malformed JSON or times out, perform one retry in
      the foreground (mirroring review-loop-controller's repair-retry rule, minus
      the injection-defense envelope since fixture-check's own raw output isn't
      attacker-controlled). If the retry also fails, record this side as
      `FAIL (dispatch error after retry)` — distinct from `FAIL (regression)` —
      and move to the next side/fixture.
   d. Parse the reviewer's JSON per `references/output-schema.md` §1 (`issues[]`;
      no `root_cause_category` field — see note above).
   e. Score `positive.diff`: PASS if `issues[]` contains at least one finding
      whose `location.file` is a file changed in `positive.diff`, treating any
      `finding_contains` substrings (case-insensitive, matched against
      title+explanation+suggestion) as corroborating-but-not-solely-authoritative
      — always print the full finding text so a human can judge a borderline
      match. On PASS, record that finding's `location` as `expected_location` for
      use in scoring the negative side.
      Score `negative.diff`: PASS if `issues[]` contains no finding whose
      `location.file`/line range overlaps `expected_location` (or, if the
      positive side did not PASS and no `expected_location` exists, PASS if
      `issues[]` has no finding at all in the file `positive.diff` changed).
3. Report a table: `pattern | issue | positive: PASS/FAIL | negative: PASS/FAIL`.
   On any FAIL (including dispatch-error FAILs), print the reviewer's actual
   findings for that side so a human can see the drift.

## When to run this

Manually, when editing a reviewer agent `.md` file or `normalize_diff.py`, before
opening a PR — confirms the edit didn't regress a pinned pattern. Not part of
`make test` / CI (see Task 4 for the CI-gated structural check). Known limitation:
nothing currently prompts a contributor to run this when a relevant file changes —
an automated reminder (e.g. a CI comment bot) is out of scope for this pass and
left as a follow-up.
