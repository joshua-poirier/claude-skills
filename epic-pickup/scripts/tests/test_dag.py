import pytest
from dag import (
    Child,
    CycleError,
    build_dag,
    parse_blocked_by,
    parse_children,
    parse_waves_table,
    topo_order,
    validate_closure,
)


def test_parse_children_extracts_number_and_label():
    body = (
        "## Sub-issues\n\n"
        "- [ ] #428 T1 — run cost & context telemetry\n"
        "- [x] #429 T2 — versioned run state\n"
    )
    result = parse_children(body)
    assert result == [
        Child(number=428, label="T1", position=0),
        Child(number=429, label="T2", position=1),
    ]


def test_parse_children_no_label_when_description_has_no_leading_token():
    body = "- [ ] #42 Add logging to skill runner\n"
    result = parse_children(body)
    assert result == [Child(number=42, label=None, position=0)]


def test_parse_children_ignores_non_checklist_lines():
    body = "Some prose mentioning #42 with no checklist marker.\n"
    assert parse_children(body) == []


def test_parse_blocked_by_returns_issue_numbers():
    assert parse_blocked_by("Blocked By: #12, #15\n\nRest of body.") == [12, 15]


def test_parse_blocked_by_case_insensitive_and_single_ref():
    assert parse_blocked_by("blocked by: #9") == [9]


def test_parse_blocked_by_returns_none_when_absent():
    """None (not []) signals "no per-ticket edge info" so callers can fall
    back to the Waves table instead of wrongly asserting zero deps."""
    assert parse_blocked_by("## Dependencies\n\nT2 (some prose).") is None


def test_parse_blocked_by_value_wrapped_to_next_line_is_not_silently_truncated():
    """The value must be on the same line as the "Blocked By:" label. If it
    wraps to a following line, the regex must fail closed (None, the safe
    "no info" fallback) rather than matching just the first wrapped line and
    silently dropping the rest (e.g. only "#12" from a "#12, #15" pair split
    across lines)."""
    body = "Blocked By:\n- #12\n- #15\n"
    assert parse_blocked_by(body) is None


def test_parse_blocked_by_whitespace_only_value_returns_none():
    """A "Blocked By:" line with only trailing whitespace and no real
    content must not match at all — regex backtracking could otherwise let
    the capture group swallow the whitespace itself, returning [] (asserting
    "confirmed zero deps") instead of None ("no info, fall back")."""
    assert parse_blocked_by("Blocked By:   \n\nRest of body.") is None


def test_parse_waves_table_real_epic_427_shape():
    body = """## Wave / dependency structure

| Wave | Ticket | Depends on | Notes |
|---|---|---|---|
| 0 — Baseline | T1 — run cost & context telemetry | none | first |
| 1 — Foundations | T2 — versioned run state | T1 | second |
| 2 — Independent | T4 — deterministic mechanical steps | T2 | third |

## Sub-issues

- [ ] #428 T1 — run cost & context telemetry
- [ ] #429 T2 — versioned run state
- [ ] #431 T4 — deterministic mechanical steps
"""
    label_to_number = {"T1": 428, "T2": 429, "T4": 431}
    result = parse_waves_table(body, label_to_number)
    assert result == {
        428: (0, []),
        429: (1, [428]),
        431: (2, [429]),
    }


def test_parse_waves_table_resolves_issue_number_refs_directly():
    body = """## Wave / dependency structure

| Wave | Ticket | Depends on |
|---|---|---|
| 0 | #10 | none |
| 1 | #11 | #10 |
"""
    result = parse_waves_table(body, {})
    assert result == {10: (0, []), 11: (1, [10])}


def test_parse_waves_table_returns_empty_dict_when_no_table():
    assert parse_waves_table("Just prose, no table.", {}) == {}


def test_parse_waves_table_unresolvable_label_is_skipped_not_raised():
    body = """## Wave / dependency structure

| Wave | Ticket | Depends on |
|---|---|---|
| 0 | T9 | none |
"""
    assert parse_waves_table(body, {}) == {}


def test_parse_waves_table_handles_missing_separator_row():
    """A table missing the markdown `|---|---|` separator row must not
    have its first real data row mistaken for that separator and dropped."""
    body = """## Wave / dependency structure

| Wave | Ticket | Depends on |
| 0 | #10 | none |
| 1 | #11 | #10 |
"""
    result = parse_waves_table(body, {})
    assert result == {10: (0, []), 11: (1, [10])}


def test_parse_children_ignores_malformed_checklist_line():
    """A line deviating from the exact `- [ ] #NNN` spacing (e.g. no space
    between the dash and the checkbox) is silently skipped, not raised."""
    body = "-[ ] #42 Missing space after dash\n- [ ] #43 Well formed\n"
    result = parse_children(body)
    assert result == [Child(number=43, label=None, position=0)]


def test_parse_children_does_not_fuse_empty_checkbox_with_later_bare_ref():
    """An empty checkbox with no ticket number (`- [ ]`) must be skipped, not
    fused across blank lines with an unrelated later bare `#NNN` reference in
    prose into a phantom child."""
    body = (
        "## Sub-issues\n\n"
        "- [ ] #428 T1 — run cost telemetry\n"
        "- [ ]\n\n"
        "#427 is the parent epic tracking this work.\n"
    )
    result = parse_children(body)
    assert result == [Child(number=428, label="T1", position=0)]


def test_parse_waves_table_duplicate_ticket_last_write_wins():
    body = """## Wave / dependency structure

| Wave | Ticket | Depends on |
|---|---|---|
| 0 | #10 | none |
| 1 | #10 | none |
"""
    assert parse_waves_table(body, {}) == {10: (1, [])}


def test_parse_children_allows_duplicate_labels():
    """parse_children does not dedupe by label; a caller building a
    label_to_number map from these results resolves to whichever entry it
    processes last."""
    body = "- [ ] #10 T1 — first\n- [ ] #11 T1 — duplicate label\n"
    result = parse_children(body)
    assert result == [
        Child(number=10, label="T1", position=0),
        Child(number=11, label="T1", position=1),
    ]


def _epic_body(waves_table: str = "") -> str:
    return (
        waves_table
        + "\n## Sub-issues\n\n"
        + "- [ ] #10 T1 — first\n"
        + "- [ ] #11 T2 — second\n"
        + "- [ ] #12 T3 — third\n"
    )


def test_build_dag_uses_blocked_by_as_authoritative():
    epic_body = _epic_body()
    child_bodies = {
        10: "no deps here",
        11: "Blocked By: #10",
        12: "Blocked By: #10, #11",
    }
    dag = build_dag(epic_body, child_bodies)
    assert dag.edges == {10: [], 11: [10], 12: [10, 11]}
    assert dag.warnings == []


def test_build_dag_falls_back_to_waves_table_when_no_blocked_by_line():
    waves_table = (
        "## Wave / dependency structure\n\n"
        "| Wave | Ticket | Depends on |\n|---|---|---|\n"
        "| 0 | T1 | none |\n| 1 | T2 | T1 |\n| 1 | T3 | T1 |\n"
    )
    epic_body = _epic_body(waves_table)
    child_bodies = {
        10: "no blocked-by line",
        11: "no blocked-by line",
        12: "no blocked-by line",
    }
    dag = build_dag(epic_body, child_bodies)
    assert dag.edges == {10: [], 11: [10], 12: [10]}
    assert dag.wave == {10: 0, 11: 1, 12: 1}


def test_build_dag_warns_on_disagreement_but_prefers_blocked_by():
    waves_table = (
        "## Wave / dependency structure\n\n"
        "| Wave | Ticket | Depends on |\n|---|---|---|\n"
        "| 0 | T1 | none |\n| 1 | T2 | T1 |\n"
    )
    epic_body = "## Sub-issues\n\n- [ ] #10 T1 — first\n- [ ] #11 T2 — second\n"
    epic_body = waves_table + "\n" + epic_body
    child_bodies = {10: "", 11: "Blocked By: none"}
    dag = build_dag(epic_body, child_bodies)
    assert dag.edges[11] == []
    assert len(dag.warnings) == 1
    assert "#11" in dag.warnings[0]


def test_build_dag_no_dependency_info_means_root_node():
    epic_body = _epic_body()
    child_bodies = {10: "plain body", 11: "plain body", 12: "plain body"}
    dag = build_dag(epic_body, child_bodies)
    assert dag.edges == {10: [], 11: [], 12: []}


def test_topo_order_linear_chain():
    epic_body = _epic_body()
    child_bodies = {10: "", 11: "Blocked By: #10", 12: "Blocked By: #11"}
    dag = build_dag(epic_body, child_bodies)
    assert topo_order(dag) == [10, 11, 12]


def test_topo_order_tie_break_by_wave_then_position():
    waves_table = (
        "## Wave / dependency structure\n\n"
        "| Wave | Ticket | Depends on |\n|---|---|---|\n"
        "| 1 | T2 | none |\n| 0 | T1 | none |\n"
    )
    epic_body = waves_table + "\n## Sub-issues\n\n- [ ] #11 T2 — b\n- [ ] #10 T1 — a\n"
    dag = build_dag(epic_body, {10: "", 11: ""})
    assert topo_order(dag) == [10, 11]


def test_topo_order_raises_cycle_error():
    epic_body = _epic_body()
    child_bodies = {10: "Blocked By: #12", 11: "Blocked By: #10", 12: "Blocked By: #11"}
    dag = build_dag(epic_body, child_bodies)
    with pytest.raises(CycleError):
        topo_order(dag)


def test_topo_order_ignores_edges_outside_the_epic():
    epic_body = "## Sub-issues\n\n- [ ] #10 T1 — first\n"
    dag = build_dag(epic_body, {10: "Blocked By: #999"})
    assert topo_order(dag) == [10]


def test_validate_closure_passes_when_selection_is_closed():
    epic_body = _epic_body()
    child_bodies = {10: "", 11: "Blocked By: #10", 12: "Blocked By: #10"}
    dag = build_dag(epic_body, child_bodies)
    assert validate_closure(dag, {10, 11}) == []


def test_validate_closure_reports_missing_dependency():
    epic_body = _epic_body()
    child_bodies = {10: "", 11: "Blocked By: #10", 12: "Blocked By: #10"}
    dag = build_dag(epic_body, child_bodies)
    errors = validate_closure(dag, {11})
    assert errors == [
        "#11 is blocked by #10, which isn't in --tickets. Add it or drop #11."
    ]


def test_validate_closure_ignores_dependency_outside_the_epic():
    epic_body = "## Sub-issues\n\n- [ ] #10 T1 — first\n"
    dag = build_dag(epic_body, {10: "Blocked By: #999"})
    assert validate_closure(dag, {10}) == []


def test_build_dag_dedupes_repeated_dependency_ref():
    """A duplicate ref in a "Blocked By:" line (e.g. "#10, #10") must not
    survive into dag.edges — otherwise validate_closure emits the same
    error line twice for one missing dependency."""
    epic_body = _epic_body()
    child_bodies = {10: "", 11: "Blocked By: #10, #10", 12: ""}
    dag = build_dag(epic_body, child_bodies)
    assert dag.edges[11] == [10]
    assert validate_closure(dag, {11}) == [
        "#11 is blocked by #10, which isn't in --tickets. Add it or drop #11."
    ]


def test_build_dag_handles_empty_sub_issues_section():
    epic_body = "## Sub-issues\n"
    dag = build_dag(epic_body, {})
    assert dag.edges == {}
    assert topo_order(dag) == []
    assert validate_closure(dag, set()) == []
