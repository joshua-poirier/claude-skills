import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ticket_limits import extract_limits  # noqa: E402


def test_out_of_scope_section_extracted() -> None:
    t = (
        "## Problem\nx\n\n## Out of scope\n- 2.5D timing\n- raising the limit\n\n"
        "## Acceptance criteria\n- [ ] y\n"
    )
    r = extract_limits(t)
    assert "2.5D timing" in r and "raising the limit" in r
    assert "- [ ] y" not in r


def test_out_of_scope_last_section_runs_to_end() -> None:
    assert "- b" in extract_limits("### Out of scope\n- a\n- b\n")


def test_do_not_sentences_extracted() -> None:
    r = extract_limits(
        "If (b) fails stop and report; do not raise the limit. Other text.\n"
    )
    assert "do not raise the limit" in r and "Other text" not in r
    for s in (
        "Don't touch X.",
        "Never edit migrations.",
        "The cache must not be cleared.",
    ):
        assert s.rstrip(".") in extract_limits(s + "\n")


def test_descriptive_do_not_sentences_ignored() -> None:
    assert (
        extract_limits(
            "## Problem\nUsers do not see the error. Admins never get a page.\n"
        )
        == ""
    )


def test_no_limits_returns_empty() -> None:
    assert extract_limits("# T\n\n## Problem\nplain\n") == ""


def test_output_capped() -> None:
    r = extract_limits("\n".join(f"- do not x{i}" for i in range(500)))
    assert len(r) <= 3000
    assert r.rstrip().endswith("[truncated]")


def test_do_not_survives_long_out_of_scope() -> None:
    bullets = [f"- item {i}" for i in range(200)]
    r = extract_limits(
        "## Out of scope\n" + "\n".join(bullets) + "\n\nDo not raise the limit.\n"
    )
    assert "Do not raise the limit" in r and "[truncated]" in r
    allowed = set(bullets) | {
        "[truncated]",
        "Out of scope:",
        "Do-not sentences:",
        "- Do not raise the limit.",
    }
    assert all(line in allowed for line in r.splitlines())


def test_out_of_scope_heading_regex_bounded_time() -> None:
    for t in ("#" + " " * 50000 + "\n", "#" + " -" * 25000 + "\n"):
        start = time.perf_counter()
        assert extract_limits(t) == ""
        assert time.perf_counter() - start < 2


def test_empty_out_of_scope_contributes_nothing() -> None:
    assert extract_limits("## Out of scope\n\n## Next\nx\n") == ""


def test_multiple_out_of_scope_sections_concatenated() -> None:
    r = extract_limits("## Out of scope\n- a\n\n## Mid\nz\n\n## Out of scope\n- b\n")
    assert r.index("- a") < r.index("- b")


def test_fenced_hash_line_does_not_end_section() -> None:
    r = extract_limits("## Out of scope\n```\n# comment\n```\n- after\n")
    assert "- after" in r


def test_out_of_scope_hyphenated_heading_extracted() -> None:
    assert "- x" in extract_limits("## Out-of-scope\n- x\n")


def test_do_not_regex_bounded_time() -> None:
    for t in (";" * 60000, ", " * 30000):
        start = time.perf_counter()
        extract_limits(t)
        assert time.perf_counter() - start < 2


def test_oversized_first_item_truncated() -> None:
    r = extract_limits("## Out of scope\n" + "x" * 5000 + "\n")
    assert r.endswith("[truncated]\n")


@pytest.mark.parametrize(
    "s", ["Fine, but do not touch x.", "Fine; don’t touch x.", "Fine: never touch x."]
)
def test_do_not_openers(s: str) -> None:
    assert s in extract_limits(s)


def test_mid_sentence_limits_extracted() -> None:
    assert "The tool must never touch X." in extract_limits(
        "The tool must never touch X.\n"
    )


@pytest.mark.parametrize(
    "s",
    [
        "The runner will never retry a failed push.",
        "We never retry a failed push.",
        "It retries and never gives up.",
        "If the push fails, the runner never retries.",
    ],
)
def test_descriptive_never_sentences_ignored(s: str) -> None:
    assert extract_limits(s + "\n") == ""


@pytest.mark.parametrize(
    "s", ["Leave X alone and do not touch Y.", "If X fails do not raise Y."]
)
def test_conjunction_and_conditional_limits_extracted(s: str) -> None:
    assert s in extract_limits(s + "\n")
