"""Surface failing CI check-runs for the current branch's open PR (issue #390).

Enrichment only: no open PR, `gh` unavailable/unauthenticated, timeout, or
malformed JSON all fail open to None — never raise. The caller (context-builder)
omits the field entirely on None; an empty list is a meaningful "checked, all
green" signal and must NOT be treated the same as None.
"""

from __future__ import annotations

import json
import logging
import subprocess  # nosec B404

logger = logging.getLogger(__name__)

_FIELDS = "name,state,link,description,bucket"


def get_ci_status(repo_root: str | None = None) -> list[dict] | None:
    """Return failing CI check-runs for the current branch's open PR.

    Returns a list of {"name", "state", "link", "description"} dicts, one per
    check whose `bucket` is "fail" (gh's own normalized pass/fail/pending/
    skipping/cancel classification — more robust than matching raw GitHub
    check-run state strings). Returns [] when checks exist and none fail.
    Returns None when there is no PR for the branch, `gh` is not installed or
    unauthenticated, the call times out, or the output cannot be parsed as a
    JSON list.

    Requires `gh` >= 2.32 for `--json` support on `pr checks`; older `gh`
    exits non-zero on the unrecognized flag, which this function already
    treats as the fail-open "no result" case.
    """
    try:
        result = subprocess.run(  # nosec B603 B607
            ["gh", "pr", "checks", "--json", _FIELDS],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None

    if result.returncode != 0:
        stderr = (
            result.stderr if isinstance(getattr(result, "stderr", None), str) else ""
        )
        if "--json" in stderr:
            # gh < 2.32 rejects the --json flag on `pr checks`; distinguish this
            # from the ordinary "no open PR for this branch" case so a team
            # doesn't mistake a stale gh binary for inactive branch state.
            logger.warning(
                "[ci-status] gh rejected --json on `gh pr checks` (likely gh < 2.32) "
                "— upgrade gh to see CI status enrichment: %s",
                stderr.strip(),
            )
        return None

    try:
        checks = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None

    if not isinstance(checks, list):
        return None

    return [
        {
            "name": c.get("name"),
            "state": c.get("state"),
            "link": c.get("link"),
            "description": c.get("description"),
        }
        for c in checks
        if isinstance(c, dict) and c.get("bucket") == "fail"
    ]
