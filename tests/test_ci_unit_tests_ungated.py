"""Regression test: unit-tests must always run like lint (issue #303).

Prior to this fix, `unit-tests` alone was gated behind a `python`
paths-filter output that never matched markdown, so PRs editing only
guarded prose (e.g. adversarial-review/agents/reviewer-architecture.md)
silently skipped unit-tests. The gate is removed entirely rather than
patched with more globs, closing the enumeration-registration defect
class named in issue #287 for this job instead of reproducing it.
"""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "pull-request.yml"


def test_unit_tests_job_gated_identically_to_lint() -> None:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    unit_tests = jobs["unit-tests"]
    lint = jobs["lint"]

    assert unit_tests.get("if") == lint.get("if"), (
        "unit-tests must be gated identically to lint -- a path-filter "
        "gate on unit-tests alone has already caused it to silently skip "
        "PRs that only edit guarded markdown (issue #303, a recurrence "
        "of #287)"
    )
    assert unit_tests.get("needs") == lint.get("needs"), (
        "unit-tests and lint should depend on the same jobs so both "
        "run under the same run-ci label gate"
    )
