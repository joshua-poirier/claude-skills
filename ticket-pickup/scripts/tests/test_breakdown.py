import json
import pathlib
import subprocess
import sys as _sys

import pytest
from breakdown import decide, extract_task_section


def test_two_tasks_both_under_threshold_decomposes() -> None:
    tasks = [
        {"task": "Task 1: Foo", "estimated_loc": 100, "files": ["a.py"]},
        {"task": "Task 2: Bar", "estimated_loc": 150, "files": ["b.py"]},
    ]
    assert decide(tasks, threshold=300) == "decompose"


def test_single_task_overrides_even_if_under_threshold() -> None:
    tasks = [{"task": "Task 1: Foo", "estimated_loc": 50, "files": ["a.py"]}]
    assert decide(tasks, threshold=300) == "override"


def test_one_task_over_threshold_overrides_whole_set() -> None:
    tasks = [
        {"task": "Task 1: Foo", "estimated_loc": 100, "files": ["a.py"]},
        {"task": "Task 2: Bar", "estimated_loc": 300, "files": ["b.py"]},
    ]
    assert decide(tasks, threshold=300) == "override"


def test_all_tasks_exactly_at_threshold_overrides() -> None:
    """>= threshold counts as over, mirroring gate.py's own >= convention."""
    tasks = [
        {"task": "Task 1: Foo", "estimated_loc": 300, "files": ["a.py"]},
        {"task": "Task 2: Bar", "estimated_loc": 300, "files": ["b.py"]},
    ]
    assert decide(tasks, threshold=300) == "override"


def test_empty_task_list_overrides() -> None:
    assert decide([], threshold=300) == "override"


_PLAN = """# Some Plan

**Goal:** stuff

### Task 1: First Component

**Files:**
- Create: `a.py`

Step 1 body.

### Task 2: Second Component

**Files:**
- Create: `b.py`

Step 1 body.
Step 2 body.

### Task 3: Third Component

Last section, runs to EOF.
No trailing heading after this.
"""


def test_extract_middle_task_section_stops_at_next_heading() -> None:
    section = extract_task_section(_PLAN, 2)
    assert section.startswith("### Task 2: Second Component")
    assert "### Task 3" not in section
    assert "Step 2 body." in section


def test_extract_first_task_section() -> None:
    section = extract_task_section(_PLAN, 1)
    assert section.startswith("### Task 1: First Component")
    assert "### Task 2" not in section


def test_extract_last_task_section_runs_to_eof() -> None:
    section = extract_task_section(_PLAN, 3)
    assert section.startswith("### Task 3: Third Component")
    assert section.rstrip().endswith("No trailing heading after this.")


def test_extract_missing_task_number_raises() -> None:
    with pytest.raises(ValueError, match="Task 99"):
        extract_task_section(_PLAN, 99)


_PLAN_FENCE_AWARE = """### Task 1: Real Heading

Body text.

~~~text
### Task 2: Fake Heading Inside A Fence
This line only looks like a heading — it's fenced example text, not real.
~~~

Body continues after the fence closes.

### Task 2: Real Second Task

Real body.
"""


def test_extract_task_section_ignores_heading_inside_fenced_block() -> None:
    """A `### Task N:`-shaped line inside a ``` or ~~~ fence (e.g. a plan
    quoting another plan's headings, as this very fixture does) must not be
    treated as a real section boundary."""
    section = extract_task_section(_PLAN_FENCE_AWARE, 1)
    assert section.startswith("### Task 1: Real Heading")
    assert "Fake Heading Inside A Fence" in section
    assert "Real body." not in section


_PLAN_NESTED_MISMATCHED_FENCE = (
    "### Task 1: Real Heading\n"
    "\n"
    "Body text.\n"
    "\n"
    "~~~text\n"
    "```\n"
    "### Task 2: Fake Heading Inside A Nested Fence\n"
    "This line is still inside the outer ~~~ fence even though an inner\n"
    "``` marker appears -- a ``` cannot close a ~~~ fence.\n"
    "```\n"
    "~~~\n"
    "\n"
    "Body continues after the outer fence closes.\n"
    "\n"
    "### Task 2: Real Second Task\n"
    "\n"
    "Real body.\n"
)


def test_extract_task_section_ignores_heading_inside_nested_mismatched_fence() -> None:
    """A ``` marker nested inside an open ~~~ fence must not close it --
    CommonMark only closes a fence on a marker of the SAME character (and at
    least as long). A '### Task N:' line still inside the still-open outer
    fence must not be mistaken for a real heading."""
    section = extract_task_section(_PLAN_NESTED_MISMATCHED_FENCE, 1)
    assert section.startswith("### Task 1: Real Heading")
    assert "Fake Heading Inside A Nested Fence" in section
    assert "Real body." not in section


_PLAN_INFO_STRING_FENCE = (
    "### Task 1: Real Heading\n"
    "\n"
    "Example of a plan quoting a fenced example:\n"
    "\n"
    "```markdown\n"
    "````text\n"
    "### Task 7: Fake Heading Behind An Info String\n"
    "````\n"
    "\n"
    "More real body for task 1.\n"
    "\n"
    "### Task 2: Real Second Task\n"
    "\n"
    "Real body.\n"
)


def test_extract_task_section_info_string_line_does_not_close_fence() -> None:
    """CommonMark 4.5: a closing fence may not carry an info string, so
    '```text' inside an open ``` fence is fence content, not a close. Treating
    it as a close would silently truncate Task 1's section mid-fence and
    surface the fenced '### Task 7' line as a real heading."""
    section = extract_task_section(_PLAN_INFO_STRING_FENCE, 1)
    assert section.startswith("### Task 1: Real Heading")
    assert "Fake Heading Behind An Info String" in section
    assert "More real body for task 1." in section
    assert "Real body." not in section


_PLAN_DUPLICATE_HEADING = """### Task 1: First

Body A.

### Task 1: First Again

Body B.
"""


def test_extract_task_section_duplicate_heading_raises() -> None:
    with pytest.raises(ValueError, match="ambiguous"):
        extract_task_section(_PLAN_DUPLICATE_HEADING, 1)


def test_cli_decide_prints_decision(tmp_path: pathlib.Path) -> None:
    payload = json.dumps(
        {
            "tasks": [
                {"task": "Task 1: Foo", "estimated_loc": 100, "files": []},
                {"task": "Task 2: Bar", "estimated_loc": 150, "files": []},
            ],
            "threshold": 300,
        }
    )
    script = pathlib.Path(__file__).parent.parent / "breakdown.py"
    result = subprocess.run(
        [_sys.executable, str(script)],
        input=payload,
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )
    assert result.returncode == 0
    assert json.loads(result.stdout) == {"decision": "decompose"}
