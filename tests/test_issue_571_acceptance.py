import pathlib
import re

SKILL = (
    pathlib.Path(__file__).resolve().parent.parent
    / "ticket-pickup"
    / "skills"
    / "ticket-pickup"
    / "SKILL.md"
)


def _text():
    return SKILL.read_text()


def test_terminal_summary_section_is_short_and_names_summary_py():
    """The `## Terminal summary` section of SKILL.md is at most 25 lines and contains `summary.py`"""
    m = re.search(r"^## Terminal summary\n(.*?)(?=^## |\Z)", _text(), re.S | re.M)
    assert m, "missing ## Terminal summary section"
    body = m.group(0).rstrip("\n").splitlines()
    assert len(body) <= 25
    assert "summary.py" in m.group(0)


def test_record_note_referenced_at_least_eight_times():
    """`grep -c 'record-note' SKILL.md` is at least `8`"""
    count = sum(1 for line in _text().splitlines() if "record-note" in line)
    assert count >= 8


def test_working_set_template_not_in_skill():
    """`grep -c 'Working-set (total)' SKILL.md` prints `0` (the template now lives in the script)"""
    assert "Working-set (total)" not in _text()
