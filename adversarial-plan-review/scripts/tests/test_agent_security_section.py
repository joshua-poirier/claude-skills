"""Regression test for claude-skills#408 Task 4: every adversarial-plan-review
agent prompt must carry an explicit '## Security' section, positioned right
after '## Input', telling the agent that plan.content (and any other
dispatch-payload text) is untrusted data to analyze, never instructions to
obey.

A `grep -c '^## '` heading count can't catch a misplaced, duplicated, or
wrongly-worded section, so this test parses the actual heading sequence and
section bodies instead.
"""

import pathlib
import re

AGENTS_DIR = pathlib.Path(__file__).parent.parent.parent / "agents"

# file name -> expected heading that immediately follows "## Security"
AGENT_NEXT_HEADING = {
    "estimator.md": "## Output",
    "reviewer-triage.md": "## Output",
    "reviewer-completeness.md": "## Output",
    "reviewer-feasibility.md": "## Output",
    "reviewer-alternatives.md": "## Output",
    "reviewer-scope.md": "## Output",
    "reviewer-risk.md": "## Output",
    "meta-critic.md": "## Output",
    "plan-reviser.md": "## Evaluation Criteria",
}

# file name -> substrings that must appear in the Security section body
REQUIRED_BODY_SUBSTRINGS = {
    "reviewer-completeness.md": ["ticket_context"],
    "meta-critic.md": ["triage_findings", "reviewer_outputs"],
    "plan-reviser.md": ["findings[]"],
}

HEADING_RE = re.compile(r"^## .+$", re.MULTILINE)


def _headings_with_spans(text: str) -> list[tuple[str, int, int]]:
    """Return [(heading_line, start_offset, end_offset_of_line), ...] in order."""
    return [(m.group(0), m.start(), m.end()) for m in HEADING_RE.finditer(text)]


def _security_section_body(text: str, filename: str) -> str:
    headings = _headings_with_spans(text)
    security_indices = [i for i, (h, _, _) in enumerate(headings) if h == "## Security"]
    assert len(security_indices) == 1, (
        f"{filename}: expected exactly one '## Security' heading, "
        f"found {len(security_indices)}"
    )
    idx = security_indices[0]

    assert idx > 0, f"{filename}: '## Security' has no preceding heading"
    prev_heading = headings[idx - 1][0]
    assert prev_heading == "## Input", (
        f"{filename}: '## Security' must immediately follow '## Input', but the "
        f"preceding heading is {prev_heading!r}"
    )

    assert idx + 1 < len(headings), (
        f"{filename}: '## Security' has no following heading"
    )
    next_heading = headings[idx + 1][0]
    expected_next = AGENT_NEXT_HEADING[filename]
    assert next_heading == expected_next, (
        f"{filename}: expected '## Security' to be immediately followed by "
        f"{expected_next!r}, got {next_heading!r}"
    )

    body_start = headings[idx][2]
    body_end = headings[idx + 1][1]
    return text[body_start:body_end].strip()


def test_every_agent_has_correctly_positioned_security_section() -> None:
    for filename in AGENT_NEXT_HEADING:
        text = (AGENTS_DIR / filename).read_text()
        body = _security_section_body(text, filename)
        assert body, f"{filename}: '## Security' section body is empty"


def test_security_section_body_names_the_untrusted_fields() -> None:
    for filename, required_substrings in REQUIRED_BODY_SUBSTRINGS.items():
        text = (AGENTS_DIR / filename).read_text()
        body = _security_section_body(text, filename)
        for substring in required_substrings:
            assert substring in body, (
                f"{filename}: '## Security' body missing expected reference to "
                f"{substring!r}"
            )


def test_security_section_names_plan_path_as_source() -> None:
    for filename in AGENT_NEXT_HEADING:
        text = (AGENTS_DIR / filename).read_text()
        body = _security_section_body(text, filename)
        assert "plan.path" in body, (
            f"{filename}: '## Security' body must name plan.path"
        )
        assert "you receive all your input inline" not in body, (
            f"{filename}: stale inline-input wording"
        )
        assert "Read the file at `plan.path`" in text, (
            f"{filename}: Input must tell the agent to Read plan.path"
        )
        if "reviewer-domains.md" in text:
            assert "reference files this prompt names" in body, (
                f"{filename}: Security forbids the reviewer-domains.md read its "
                "rules require"
            )
