## Phase 1 — Read ticket(s)

**Progress signal:**
```
Phase 1 / 6 — reading ticket(s) from <github_repo>…
```

Run `ticket_read.py` directly in this session, not as a sub-agent:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/ticket_read.py" --ticket <ticket> --source <source> --repo <github_repo> --out .context/ticket.md \
  $( [ -n "<epic>" ] && printf -- '--epic %s' "<epic>" )
```

Substitute `<epic>` per Step 3's empty-string rule.

It prints one JSON line: `{"status": "success", "path": ".context/ticket.md"}`
on success, or `{"status": "failed", "error": "<message>"}` on a non-zero
exit. Verify `.context/ticket.md` exists and the script reported
`"status": "success"`. If not, abort:

```
Error: Phase 1 failed — .context/ticket.md was not written.
<error>
```

`<error>` is the script's `error`, printed verbatim (for Jira it can hold setup steps).

Record run state:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" update-phase --run-dir ".context/runs/$RUN_ID" \
  --phase phase1 --status success|failure
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run_state.py" record-artifact-hash --run-dir ".context/runs/$RUN_ID" \
  --name ticket.md --path .context/ticket.md
```

Skip `record-artifact-hash` entirely if the phase failed (`.context/ticket.md`
was never written, so there is nothing to hash).

### Claim the ticket [controller step — best-effort]

Assign `<ticket>` to the signed-in `gh` user and move its GitHub Project
Status to "In Progress".

Under `--source jira`, do not run `ticket_claim.py`; record the `warning` note `ticket claim skipped: not supported for Jira yet` (Phase 2 step 4's `record-note` rule) and skip to the **Progress signal** below.

Otherwise run:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/ticket_claim.py" --ticket <ticket> --repo <github_repo>
```

It prints one JSON line with `status` (`success`, `partial`, or `failed`),
`assigned`, `moved` (project ids), and `errors`. Never block the run: if
`status` is not `success`, print `Warning: could not fully claim #<ticket>:
<errors>`, record that line as a `warning` note (`--value-file`, Phase 2 step 4's `record-note` rule), and continue. Do not claim
`--epic` — only the ticket being worked.

**Progress signal:**
```
Tickets saved to .context/ticket.md.
```
