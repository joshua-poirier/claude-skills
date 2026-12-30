import ticket_limits


def test_ac1_no_limits_returns_empty() -> None:
    assert ticket_limits.extract_limits("Add a flag.\n\n## Notes\nPlain text.\n") == ""


def test_ac1_out_of_scope_section_is_extracted() -> None:
    text = "## Goal\nShip it.\n\n## Out of scope\n- the web UI\n\n## Notes\nlater\n"
    out = ticket_limits.extract_limits(text)
    assert out.startswith("Out of scope:\n")
    assert "the web UI" in out
    assert "later" not in out


def test_ac1_do_not_sentence_is_extracted() -> None:
    out = ticket_limits.extract_limits("Add a flag. Do not touch the CLI parser.")
    assert out.startswith("Do-not sentences:\n")
    assert "Do not touch the CLI parser." in out


def test_ac1_output_is_capped_at_3000_chars() -> None:
    oos = "\n".join(f"- item {i} " + "x" * 80 for i in range(200))
    do_not = "\n".join(
        f"Do not change module {i} " + "y" * 80 + "." for i in range(200)
    )
    out = ticket_limits.extract_limits(f"## Out of scope\n{oos}\n\n{do_not}\n")
    assert 0 < len(out) <= 3000
