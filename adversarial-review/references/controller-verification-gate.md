# Controller verification gate

```
    if mode == 'apply':
        Resolve repo_root = `git rev-parse --show-toplevel` (absolute path).
        Emit: "Verification gate: running suite/linter before declaring convergence…"
        Invoke run_verification.verify(repo_root, timeout=600) via the subprocess
        one-liner below (Step 2; imported from the installed plugin). Parse its stdout as
        a JSON list of result dicts. Treat ALL of the following as a non-blocking
        inconclusive no-op (emit a warning, set results = [], do NOT block):
          - non-zero exit of the one-liner
          - empty stdout, or stdout that fails to parse as JSON (JSONDecodeError)
          - import/path error
        Append {round: N, results: results} to verification_runs.
        Emit: "Verification gate complete: <per-command summary — see Task/Step in Terminal summary>."

        failed = [r for r in results if r["status"] == "failed"]
        # Reset the block counter for every command that passed this attempt.
        for r in results:
            if r["status"] == "passed":
                _verification_block_counts[r["cmd_signature"]] = 0
        # Emit each inconclusive command inline so skips are never silent.
        for r in results:
            if r["status"] == "inconclusive":
                Emit: "  not executed: <r.kind> (<r.reason>)"

        if failed:
            # Consecutive-block guard: an unfixable command must not burn every
            # remaining round through full reviewer fan-outs.
            for r in failed:
                sig = r["cmd_signature"]
                _verification_block_counts[sig] = _verification_block_counts.get(sig, 0) + 1
            if any(_verification_block_counts[r["cmd_signature"]] >= 2 for r in failed):
                Emit: "Warning: a verification command has blocked convergence 2
                       consecutive times. Stopping early as cap-hit rather than
                       burning the remaining rounds."
                → STOP (cap-hit; `controller-terminal.md` classifies this from verification_runs even when no
                         open ledger issue exists)

            # Resolve the anchor the Phase D generalist will attach the finding to.
            # Priority order:
            #   1. Traverse diff_payload["files"] in document order; pick the first
            #      entry with side == "new" and a non-empty hunks list; anchor =
            #      {file: entry["path"], side: "new",
            #       start_line: hunks[0]["start_line"], end_line: hunks[0]["start_line"]}.
            #   2. Else: pick the first OPEN ledger issue ordered by
            #      (first_seen_round asc, id asc) whose location is non-null;
            #      anchor = that issue's location (file/side/start_line/end_line).
            #   3. Else (no new-side diff entry and no located open issue):
            #      anchor = {file: <repo_root absolute path>, side: "new",
            #                start_line: 1, end_line: 1}.

            # Build the structured payloads and curate them through the standard
            # meta-critic + ledger-integration path (the same machinery Phase D's
            # D5/D6 use, in controller-phase-d.md). NOTE: this is NOT a literal re-run of Phase D's reviewer
            # fan-out (which has its own skip conditions and scope-set
            # computation) — it is a targeted curation of pre-formed findings.
            verification_failures = [
                build_verification_finding(r, anchor) for r in failed
            ]
            # 1. Present verification_failures to the meta-critic as the issues of
            #    a synthetic reviewer named "verification-gate" (reuse the Phase D
            #    meta-critic dispatch shape; these issues are already severity=high
            #    with root_cause_category="tooling-verification-failure", title,
            #    explanation, suggestion, and location). Assign each a
            #    source_issue_id of "verification-<index>" to satisfy the raw-issue
            #    schema (output-schema §1); drop the cmd_signature field (it is not
            #    part of the issue schema — the controller already recorded it in
            #    _verification_block_counts above). The meta-critic dedups and
            #    normalises exactly as for any reviewer output.
            # 2. Write the gate's meta-critic output verbatim (strip one surrounding
            #    ```json/``` fence if present; change nothing else) to
            #    .adversarial-review/outputs/round-<N>/verification-meta-critic.json
            #    and run (same --add-only command as Phase D's D6):
            #      python3 "<skill_base_dir>/../../scripts/ledger.py" reconcile \
            #        --run-dir .adversarial-review --round <N> --min-severity <min_severity> \
            #        --curated .adversarial-review/outputs/round-<N>/verification-meta-critic.json \
            #        --diff .adversarial-review/context-round-<N>.json --add-only
            #    (no reviewer-outputs flag). A recurring failure dedups to a single
            #    issue via the standard canonical_key. sources[] records
            #    reviewer="verification-gate". Any non-zero exit (including FM-8)
            #    is a warning: log it and skip the gate's ledger integration,
            #    same as D6, and say "not recorded in the ledger" in the Emit below;
            #    the consecutive-block guard above still bounds the forced rounds.
            #    On success, load .adversarial-review/ledger.json as `ledger`.
            # 3. Recompute reviewer convergence: the new open high issue(s) make the
            #    run non-converged.
            Set converged = false   # the new open high issue(s) un-converge the run
            Emit:
                "Forcing round <N+1>: verification gate found <k> failing command(s)
                 (<comma-separated kinds>); routed through Phase D and re-engaging
                 the implementer. Will not converge on a red suite/linter."
            # fall through to the cap check / N += 1 — do NOT evaluate the new-code
            # gate this round (the two gates are mutually exclusive per round).
```

**Step 2-bash: Verification gate subprocess one-liner.**

Import `run_verification` from the installed plugin
(`<skill_base_dir>/../../scripts`), as every other script call in this skill does.
`repo_root` is only the directory `verify()` inspects, never an import source:
anchoring the import to `repo_root` fails with `ModuleNotFoundError` in every
repository other than claude-skills (the gate then reports inconclusive and never
runs), and would execute whatever file the reviewed repository keeps at that path.
Substitute `<skill_base_dir>` with the "Base directory for this skill" path from
your runtime context header and `REPO_ROOT` with the output of
`git rev-parse --show-toplevel`.

Each command can take up to 600s, and a timed-out test suite then runs a
targeted fallback with another 600s, so the call can outlast a foreground Bash
call's 600s cap, which would kill it before the fallback runs. Run it with the
Bash tool's `run_in_background: true` and `timeout: 3600000`, and wait for its
completion notification before parsing stdout:

```bash
REPO_ROOT="$(git rev-parse --show-toplevel)" python3 -c "
import json, os, sys
repo_root = os.environ['REPO_ROOT']
sys.path.insert(0, '<skill_base_dir>/../../scripts')
from run_verification import verify
try:
    with open(os.path.join(repo_root, '.adversarial-review', 'run.json')) as f:
        base = json.load(f).get('base_ref')
except (OSError, ValueError, AttributeError):
    base = None
commands, results = verify(repo_root, timeout=600, base=base)
for r, c in zip(results, commands):
    r['cmd_signature'] = c['kind'] + '|' + ' '.join(c['cmd'])
print(json.dumps(results))
"
```

`base_ref` is read inside Python from `run.json` (written by `init_run.py`); a missing file or key means no `base`, so no targeted fallback. Nothing from it is interpolated into shell text. `repo_root` is passed via the `REPO_ROOT` environment variable rather than substituted as a literal into the inline Python string: a raw substitution would break (and could execute injected Python) if the path ever contained a quote character — the env-var form is injection-safe.

**Verification gate (ticket #234) semantics and guarantees:**

- The verification gate runs **inside** the `converged` branch, **before** the new-code gate, and only in apply mode. It and the new-code gate are mutually exclusive within a round: if verification routes findings through Phase D, the new-code gate is not evaluated that round.
- Only a `failed` (ran-to-completion, non-zero, not attributable to a missing venv) command blocks. `inconclusive` (binary missing / timeout / missing venv / toolchain version mismatch) and "no commands detected" never block — they are reported inline (no silent skip) — so the loop can always terminate. A version mismatch is reported as `inconclusive` with the detected vs required versions so the operator can install the correct toolchain; the gate never runs the wrong CLI and trusts its result.
- A `test` command that times out with a `base` set runs the test files that read the changed files (`targeted_test_command`). A targeted failure is `failed` and blocks; a targeted pass stays `inconclusive` with `scope: "targeted"`, so the report never presents a partial run as a full pass.
- Failures are curated by the standard meta-critic + ledger-integration path (the same machinery Phase D's D5/D6 use, in `controller-phase-d.md`), presented as the issues of a synthetic `verification-gate` reviewer. No bespoke `canonical_key` formula or ledger write is introduced: `ledger.py reconcile --add-only` computes `id`/`canonical_key`/`snippet_fingerprint` on the anchor location, so a recurring failure dedups to a single ledger issue via the standard key.
- The consecutive-block guard fires an early `cap-hit` STOP after 2 consecutive blocks by the same `cmd_signature`, preventing an unfixable command from burning every remaining round through full reviewer fan-outs. A deferred/rejected implementer verdict does not suppress the gate: the next convergence attempt re-evaluates the command and re-injects a finding if it still fails.
- `max_rounds` remains the outer hard backstop.
- **Security trust boundary:** the gate executes repo-defined commands (`make lint`, `make test`, `terraform test`) via `subprocess.run` without sandboxing, using the invoking user's OS privileges. Run adversarial-review in apply mode only on trusted branches. Emitted commands are constrained to the detection table (ruff/pytest/make/terraform) — a Makefile target is only honoured when its recipe invokes one of them, except that an empty-recipe `lint:` aggregate is honoured when any prerequisite (up to two levels) does. Make still runs every prerequisite of an honoured target, including ones that invoke no known tool (e.g. `lint: lint-ruff db-reset` runs `db-reset`), so the guard limits which targets are selected, not everything they execute.
