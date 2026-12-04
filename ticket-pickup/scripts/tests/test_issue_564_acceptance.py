import pathlib

import pytest

SKILL = (
    pathlib.Path(__file__).resolve().parents[2]
    / "skills"
    / "ticket-pickup"
    / "SKILL.md"
)


@pytest.fixture(scope="module")
def text():
    return SKILL.read_text()


def test_skill_does_not_import_decide_from_breakdown(text):
    """Criterion: grep -c 'from breakdown import decide' prints 0."""
    assert "from breakdown import decide" not in text


def test_skill_does_not_probe_sub_issues_with_per_page(text):
    """Criterion: grep -c 'sub_issues?per_page=1' prints 0."""
    assert "sub_issues?per_page=1" not in text


def test_skill_references_gate_file_at_least_twice(text):
    """Criterion: grep -c -- '--gate-file' is at least 2."""
    assert text.count("--gate-file") >= 2


@pytest.mark.parametrize(
    "marker",
    [
        "Change-size gate:",
        "auto-splitting into sub-issues",
        "auto-overriding with --allow-large",
        "Handing off to /epic-pickup --epic",
        "already has sub-issues",
        "could not fully decompose ticket",
    ],
)
def test_skill_keeps_operator_facing_strings(text, marker):
    """Criterion: these strings are still present."""
    assert marker in text
