"""Content guard for the reviewer-generalist Airflow-Variable-vs-OS-env check
(issue #275).

Regression guard: reviewer-generalist and reviewer-security passed
pipelines/.env.example clean in substra PR #734 even though three documented
keys were consumed via Airflow Variable.get() rather than os.environ, which
means (a) a plain key never activates the Variable (needs the AIRFLOW_VAR_
prefix) and (b) a blank AIRFLOW_VAR_X= assignment shadows the
airflow_settings.yaml default, causing silent data loss. The check lives in a
prompt spec, so this test pins the guidance against edits.

The fix is scoped to reviewer-generalist.md only (not reviewer-security.md) —
see the plan's scope decision. Both failure modes are correctness bugs with no
attacker involved, which is reviewer-generalist's own documented boundary for
owning a finding.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GENERALIST = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-generalist.md"
SECURITY = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-security.md"

SECTION_HEADING = "Airflow Variable vs. OS Environment Variable Representation"


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def _extract_subsection(text: str, heading: str) -> str:
    """Return the body of the '### <heading>' subsection, or '' if not found."""
    parts = re.split(r"(?m)^### ", text)
    for part in parts:
        if part.lower().startswith(heading.lower()):
            return re.split(r"(?m)^(?:## |---\s*$)", part)[0]
    return ""


def test_generalist_has_scope_bullet() -> None:
    text = _read(GENERALIST)
    assert re.search(
        r"airflow variable vs\.? os environment variable", text, re.IGNORECASE
    ), (
        "reviewer-generalist.md must add an 'Airflow Variable vs. OS environment "
        "variable representation' Scope bullet (issue #275)"
    )


def test_generalist_has_edge_case_subsection() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, SECTION_HEADING)
    assert section, f"### {SECTION_HEADING} subsection not found"


def test_generalist_states_airflow_var_prefix_rule() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, SECTION_HEADING)
    assert section, f"### {SECTION_HEADING} subsection not found"
    assert "AIRFLOW_VAR_" in section
    assert "Variable.get(" in section


def test_generalist_states_blank_shadow_rule() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, SECTION_HEADING)
    assert section, f"### {SECTION_HEADING} subsection not found"
    assert "shadow" in section.lower()
    assert "default" in section.lower()


def test_generalist_assigns_expected_severities() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, SECTION_HEADING)
    assert section, f"### {SECTION_HEADING} subsection not found"
    assert "Flag as `medium`" in section, "missing-prefix rule must be medium severity"
    assert "Flag as `high`" in section, "blank-shadow rule must be high severity"


def test_generalist_includes_worked_example() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, SECTION_HEADING)
    assert section, f"### {SECTION_HEADING} subsection not found"
    assert "SUBSTRA_CATALOG_DB_PATH" in section
    assert "sqlite3.connect" in section


def test_generalist_maps_to_existing_unhandled_edge_case_category() -> None:
    text = _read(GENERALIST)
    section = _extract_subsection(text, SECTION_HEADING)
    assert section, f"### {SECTION_HEADING} subsection not found"
    assert "correctness-unhandled-edge-case" in section
    assert "no new controlled" in section.lower() or "no new" in section.lower()


def test_generalist_has_grep_carve_out_exception() -> None:
    text = _read(GENERALIST)
    assert "Airflow Variable consumption lookup" in text, (
        "reviewer-generalist.md Rule 1 must add a grep carve-out exception for "
        "Airflow Variable consumption lookup (issue #275)"
    )


def test_security_reviewer_not_duplicated() -> None:
    # Scope decision: this check is generalist-only. Guard against future drift
    # duplicating the full guidance into reviewer-security.md.
    security_text = _read(SECURITY)
    assert "AIRFLOW_VAR_" not in security_text
    assert "Variable.get(" not in security_text
