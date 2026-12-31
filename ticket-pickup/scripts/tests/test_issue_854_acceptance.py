from collections import Counter

from lint_gate import new_errors, parse


def test_ac2_parse_drops_position_and_keys_by_relative_path():
    out = "/r/pkg/a.py:3:1 - error: bad (reportX)\n"
    assert parse(out, "/r") == Counter({("pkg/a.py", "bad (reportX)"): 1})


def test_ac2_parse_ignores_line_numbers():
    assert parse("/r/a.py:3:1 - error: m\n", "/r") == parse(
        "/r/a.py:99:7 - error: m\n", "/r"
    )


def test_ac3_new_errors_reports_only_excess_in_changed_files():
    base = parse("/r/a.py:1:1 - error: m\n", "/r")
    head = parse("/r/a.py:1:1 - error: m\n/r/a.py:2:1 - error: m\n", "/r")
    assert [e.split(": ", 1)[0] for e in new_errors(base, head, {"a.py"})] == ["a.py"]
    assert new_errors(base, head, {"b.py"}) == []


def test_ac3_new_errors_is_sorted():
    head = parse("/r/b.py:1:1 - error: z\n/r/a.py:1:1 - error: y\n", "/r")
    result = new_errors(Counter(), head, {"a.py", "b.py"})
    assert result == sorted(result)
    assert len(result) == 2
