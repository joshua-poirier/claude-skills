"""Scan RAW git diff text for removed Terraform protection controls.

This consumes the RAW unified git diff text (output of `git diff <base_ref>`),
NOT the parsed `diff_payload` produced by `normalize_diff.parse_diff`. WHY: for a
*modified* file, `parse_diff` only retains new-side lines (added `+` and context
` `); it drops removed (`-`) lines entirely. Only a whole-file deletion
(`+++ /dev/null`) produces a `side: "old"` entry. As a result, a removed
`prevent_destroy = true` line in an otherwise-edited file never reaches any
reviewer. This script closes that gap (issue #169 gap 2) by scanning the raw
diff for removed protection lines and emitting findings.

Each finding is anchored to a NEARBY *new-side* line that IS present in the
parsed hunk, so the controller's `diff_snippet(payload, file, start, end)`
fingerprinting can resolve it. The new-side line numbering here MUST match
`parse_diff`'s new-side numbering exactly.

Limitations:
- Anchor collisions: two removals close together could in principle anchor to
  the same new-side line; we pick the most distinctive nearby line within a
  5-line window to reduce (but not fully eliminate) collisions in the dedup
  ledger.
- Pure-deletion hunks (`new_len == 0`, no new-side lines at all) are skipped
  explicitly when the hunk header carries a new-side count of 0: there is no
  new-side line to anchor to, and we deliberately do NOT implement an
  `anchor_side="old"` fallback because `parse_diff` would not retain those lines
  for a modified file anyway. A hunk whose new-side count is implicit (e.g.
  `@@ -5,3 +8 @@`) defaults to a new length of 1 and is NOT treated as a
  pure-deletion hunk.
"""

from __future__ import annotations

import logging
import re

_log = logging.getLogger(__name__)


# Terraform file extensions we scan. Other files (docs, code) are ignored.
_TF_SUFFIXES = (".tf", ".tfvars", ".tf.json")

# Match a removed protection line. Keyed by attribute name so we can report
# which attribute was removed. Only `= true` matches; `= false` must NOT match.
_PROTECTION_RE = re.compile(
    r"^\s*(?P<attr>prevent_destroy|deletion_protection|termination_protection)"
    r"\s*=\s*true\b"
)

# Hunk header: same shape parse_diff matches. Captures old start, new start, and
# (optionally) the new length `d`.
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _is_distinctive(stripped: str) -> bool:
    """A line is distinctive if it has >10 stripped chars and isn't a lone brace/blank."""
    if not stripped:
        return False
    if stripped in ("{", "}", "[", "]", "(", ")"):
        return False
    return len(stripped) > 10


def check_lifecycle_protection_removal(diff_text: str) -> list[dict]:
    """Return findings for removed prevent_destroy/deletion_protection/termination_protection.

    Input is RAW unified git diff text (NOT the parsed diff_payload). One finding
    dict per removed protection line, in document order. Returns [] (never raises)
    on empty/non-string input or any parse error.
    """
    # Empty-string / non-string handled before parsing.
    if not isinstance(diff_text, str) or diff_text == "":
        return []

    try:
        findings: list[dict] = []

        new_path: str | None = None
        skip_file = False  # True for /dev/null and non-Terraform files

        in_hunk = False
        new_no = 0  # next new-side line number
        new_len = 1  # new-side length from the active hunk header (default 1)
        # Remembered new-side lines seen so far in this hunk, as
        # (new_line_number, stripped_content), for backward distinctiveness scan.
        new_side_seen: list[tuple[int, str]] = []
        has_new_side_line = False

        # We need forward-looking anchor selection (rule 2). To keep a single
        # linear pass we collect "pending" removals that occur before any
        # new-side line, then resolve them against the next new-side lines in
        # the same hunk. Each pending entry is a dict tracking the removed line,
        # the matched attribute, the first following new-side line (fallback),
        # and how many following new-side lines we have inspected so far.
        pending_removals: list[dict] = []

        lines = diff_text.splitlines()

        def _reset_hunk_state() -> None:
            nonlocal new_side_seen, has_new_side_line, pending_removals
            new_side_seen = []
            has_new_side_line = False
            pending_removals = []

        def _flush_pending_at_hunk_end() -> None:
            # Pending removals not yet resolved at hunk end: anchor each to its
            # recorded fallback (first following new-side line) if it had one.
            # A pure-deletion hunk (no new-side line at all) leaves fallback
            # None, so the removal is dropped (rule 3).
            for pr in pending_removals:
                if pr["fallback"] is not None:
                    findings.append(
                        _make_finding(
                            pr["new_path"],
                            pr["fallback"],
                            pr["removed_line"],
                            pr["attr"],
                        )
                    )
            pending_removals.clear()

        def _backward_anchor(before_line: int) -> int:
            # Scan emitted new-side lines backward applying the distinctiveness
            # tiebreaker, walking out up to 5 new-side lines. Fall back to the
            # immediately preceding new-side line if none qualifies.
            fallback = before_line
            checked = 0
            for line_no, stripped in reversed(new_side_seen):
                checked += 1
                if checked > 5:
                    break
                if _is_distinctive(stripped):
                    return line_no
            return fallback

        for line in lines:
            if line.startswith("diff --git "):
                if in_hunk:
                    _flush_pending_at_hunk_end()
                in_hunk = False
                new_path = None
                skip_file = False
                _reset_hunk_state()

            elif line.startswith("--- "):
                # old-side path; not needed for new-side anchoring.
                continue

            elif line.startswith("+++ "):
                raw = line[4:]
                if raw == "/dev/null":
                    # Whole-file deletion — out of scope.
                    new_path = None
                    skip_file = True
                else:
                    new_path = raw[2:] if raw.startswith("b/") else raw
                    skip_file = not new_path.endswith(_TF_SUFFIXES)

            elif line.startswith("@@ "):
                if in_hunk:
                    _flush_pending_at_hunk_end()
                m = _HUNK_RE.match(line)
                if not m:
                    # Corrupt/truncated hunk header: leave hunk inactive so its
                    # body lines are ignored rather than mis-numbered.
                    in_hunk = False
                    _reset_hunk_state()
                    continue
                new_start = int(m.group(3))
                new_len = int(m.group(4)) if m.group(4) is not None else 1
                new_no = new_start
                _reset_hunk_state()
                if new_len == 0:
                    # Documented pure-deletion case (issue #169 gap 2): the
                    # hunk's new side has zero lines, so it only destroys
                    # content (resource destruction, out of scope) and has no
                    # resolvable new-side anchor. Deactivate the hunk so its
                    # `-` body lines are skipped. NOTE: an *implicit* new-side
                    # count (e.g. `@@ -5,3 +8 @@`) defaults new_len to 1 and is
                    # NOT caught here. The implicit drop below (no new-side line
                    # -> pending removals discarded) remains as a safety net.
                    in_hunk = False
                    continue
                in_hunk = True

            elif in_hunk:
                if skip_file:
                    continue
                if not line:
                    continue

                marker = line[0]
                body = line[1:]

                if marker == "\\":
                    # "\ No newline at end of file" — no-op; does not increment
                    # new_no and is not a removal.
                    continue

                if marker == "+":
                    stripped = body.strip()
                    new_side_seen.append((new_no, stripped))
                    has_new_side_line = True
                    _resolve_pending(pending_removals, findings, new_no, stripped)
                    new_no += 1

                elif marker == " ":
                    stripped = body.strip()
                    new_side_seen.append((new_no, stripped))
                    has_new_side_line = True
                    _resolve_pending(pending_removals, findings, new_no, stripped)
                    new_no += 1

                elif marker == "-":
                    # Removed line: does not change new_no.
                    pm = _PROTECTION_RE.match(body)
                    if pm is None:
                        continue
                    attr = pm.group("attr")
                    if has_new_side_line:
                        # Rule 1: anchor backward to an already-emitted new-side
                        # line (the line just before this removal is new_no - 1).
                        anchor_line = _backward_anchor(new_no - 1)
                        findings.append(
                            _make_finding(new_path, anchor_line, body, attr)
                        )
                    else:
                        # Rule 2: removal is the first body line; defer to the
                        # following new-side line(s). Rule 3 (pure deletion with
                        # no new-side line) leaves fallback None -> dropped.
                        pending_removals.append(
                            {
                                "removed_line": body,
                                "attr": attr,
                                "new_path": new_path,
                                "fallback": None,
                                "seen": 0,
                            }
                        )

        # End of input: flush trailing hunk's unresolved pending removals.
        if in_hunk:
            _flush_pending_at_hunk_end()

        return findings
    except Exception as e:
        _log.warning("check_lifecycle_protection_removal: parse error: %s", e)
        return []


def _resolve_pending(
    pending_removals: list[dict],
    findings: list[dict],
    line_no: int,
    stripped: str,
) -> None:
    """Anchor pending (forward-looking) removals to a distinctive new-side line.

    Called as each new-side line (line_no, stripped) is encountered. For every
    pending removal we apply the distinctiveness tiebreaker over a 5-new-side-
    line window: anchor to the first distinctive following line; if 5 lines pass
    with none distinctive, anchor to the first following line (the fallback).
    Resolved removals are removed from the pending list.
    """
    if not pending_removals:
        return
    still_pending: list[dict] = []
    has_claimed_this_line = False
    for pr in pending_removals:
        # Record the first following new-side line as the fallback anchor.
        if pr["fallback"] is None:
            pr["fallback"] = line_no
        pr["seen"] += 1
        if _is_distinctive(stripped) and not has_claimed_this_line:
            findings.append(
                _make_finding(
                    pr["new_path"], line_no, pr["removed_line"], pr["attr"]
                )
            )
            has_claimed_this_line = True
        elif pr["seen"] >= 5:
            # Window exhausted without a distinctive line: use the fallback.
            findings.append(
                _make_finding(
                    pr["new_path"], pr["fallback"], pr["removed_line"], pr["attr"]
                )
            )
        else:
            # If an earlier removal in this call already claimed this distinctive
            # line, reset fallback so this removal anchors to the next available
            # new-side line rather than collapsing to the same anchor.
            if has_claimed_this_line and pr["fallback"] == line_no:
                pr["fallback"] = None
            still_pending.append(pr)
    pending_removals[:] = still_pending


def _make_finding(
    new_path: str | None, anchor_line: int, removed_line: str, attr: str
) -> dict:
    raw_path = new_path or ""
    # Sanitise path and raw diff line before embedding in LLM-facing strings.
    file_path = raw_path.replace("\n", " ").replace("\r", " ")
    removed_line_safe = removed_line.replace("\n", " ").replace("\r", " ")
    return {
        "file": file_path,
        "anchor_side": "new",
        "anchor_line": anchor_line,
        "removed_line": removed_line_safe,
        "protection_attr": attr,
        "severity": "high",
        "title": (
            f"Removed `{attr} = true` from an existing resource ({file_path})"
        ),
        "explanation": (
            # Use the validated attr name rather than the raw diff line so
            # that trailing comment text (e.g. "prevent_destroy = true  # INJECT")
            # cannot reach the LLM prompt as adversarial instruction.
            f"The attribute `{attr} = true` was removed from `{file_path}`. "
            f"Removing `{attr} = true` strips a guard that prevents Terraform "
            f"from destroying or replacing this resource. If applied, the next "
            f"plan could destroy the resource and its data irreversibly."
        ),
        "suggestion": (
            "Restore `lifecycle { prevent_destroy = true }` (or "
            "`deletion_protection`/`termination_protection`) unless the PR "
            "explicitly justifies removing this control."
        ),
    }
