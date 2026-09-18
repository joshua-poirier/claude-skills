"""Regression test for the count-cap jq filter used by Phase 6's
--improve-review context builder prompt (SKILL.md, `## PR Record` and
`## Copilot Record` sections) to bound comments/reviews by count, in
addition to the existing ~200 KB byte cap.

CAP_FILTER below is a **verbatim copy** of the filter string embedded in
SKILL.md's prompt text — SKILL.md prompt text isn't importable Python. The
two cannot drift silently: test_structural_regression.py imports this
constant and asserts it appears verbatim in the live SKILL.md, so editing
one without the other fails that test.
"""

import json
import shutil
import subprocess

import pytest

CAP_FILTER = (
    'sort_by(.createdAt // .submittedAt // .created_at // "") | reverse '
    "| {kept: .[0:40], total: length, "
    "omitted: (if length > 40 then length - 40 else 0 end)}"
)

pytestmark = pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")


def _run_cap(items: list) -> dict:
    proc = subprocess.run(
        ["jq", "-c", CAP_FILTER],
        input=json.dumps(items),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def test_cap_returns_all_items_when_under_cap() -> None:
    items = [
        {"createdAt": "2026-01-01T00:00:00Z"},
        {"createdAt": "2026-01-02T00:00:00Z"},
    ]
    result = _run_cap(items)
    assert result["total"] == 2
    assert result["omitted"] == 0
    assert [i["createdAt"] for i in result["kept"]] == [
        "2026-01-02T00:00:00Z",
        "2026-01-01T00:00:00Z",
    ]


def test_cap_keeps_most_recent_items_when_over_cap() -> None:
    items = [{"id": i, "createdAt": f"2026-01-{i:02d}T00:00:00Z"} for i in range(1, 51)]
    result = _run_cap(items)
    assert result["total"] == 50
    assert result["omitted"] == 10
    assert len(result["kept"]) == 40
    assert [item["id"] for item in result["kept"]][:3] == [50, 49, 48]


def test_cap_falls_back_across_timestamp_key_variants() -> None:
    """gh pr view --json comments -> createdAt, gh pr view --json reviews ->
    submittedAt, and the REST inline-comments endpoint -> created_at
    (snake_case). One filter must sort correctly across a mix."""
    items = [
        {"id": "a", "createdAt": "2026-01-01T00:00:00Z"},
        {"id": "b", "submittedAt": "2026-01-03T00:00:00Z"},
        {"id": "c", "created_at": "2026-01-02T00:00:00Z"},
    ]
    result = _run_cap(items)
    assert [item["id"] for item in result["kept"]] == ["b", "c", "a"]
    assert result["omitted"] == 0


def test_cap_treats_a_malformed_null_list_entry_as_oldest_without_crashing() -> None:
    """Defensive coverage for a malformed `null` array entry, not the
    ghost-author case specifically: a ghost-authored comment is a full
    object with a null `.user` field (see the Copilot Record section's
    `// ""` null-guard for `.user.login`), which CAP_FILTER sorts normally
    since it never touches `.user`. This test instead covers a bare `null`
    element reaching CAP_FILTER — `null.createdAt` evaluates to `null` in
    jq, not an error, so it sorts as "oldest" and is dropped first when over
    the cap, instead of aborting the whole pipeline."""
    items = [None, {"id": "has-ts", "createdAt": "2026-01-01T00:00:00Z"}]
    result = _run_cap(items)
    assert result["total"] == 2
    assert result["omitted"] == 0
    assert result["kept"][0]["id"] == "has-ts"
