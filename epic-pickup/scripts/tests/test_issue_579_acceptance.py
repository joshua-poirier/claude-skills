"""Acceptance tests for #579 (drift check moved into drift_check.py)."""

import inspect
import pathlib

import drift_check
import epic_runner

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent / "skills" / "epic-pickup" / "SKILL.md"
).read_text()


def _runner(fetch_rc=0, known=("a", "b"), merge=None):
    merge = merge or {}

    def run(cmd):
        if cmd[1] == "fetch":
            return fetch_rc, ""
        if cmd[1] == "rev-parse":
            return (0 if cmd[-1].rsplit("/", 1)[-1] in known else 1), ""
        if cmd[1] == "merge-tree":
            return merge.get(cmd[-1].rsplit("/", 1)[-1], (0, "tree\n"))
        raise AssertionError(cmd)

    return run


def test_all_clean() -> None:
    # covers: all clean
    lines, counts = drift_check.check(["a", "b"], _runner())
    assert lines[-1].startswith("Drift: none")
    assert counts == {"conflicts": 0, "failed": 0, "total": 2}


def test_conflict_lists_its_files() -> None:
    # covers: one conflict listing its files
    run = _runner(merge={"a": (1, "tree\nx.py\ny.py\n\nCONFLICT msg\n")})
    lines, counts = drift_check.check(["a", "b"], run)
    assert "drift: a" in lines
    assert "x.py" in lines and "y.py" in lines
    assert "CONFLICT msg" not in lines
    assert counts["conflicts"] == 1


def test_branch_not_found() -> None:
    # covers: branch not found
    lines, counts = drift_check.check(["missing"], _runner())
    assert any("check failed: missing" in ln and "not found" in ln for ln in lines)
    assert counts["failed"] == 1
    assert not lines[-1].startswith("Drift: none")


def test_invalid_name() -> None:
    # covers: invalid name
    lines, counts = drift_check.check(["-bad"], _runner())
    assert any(ln.startswith("check failed: -bad") for ln in lines)
    assert counts["failed"] == 1


def test_merge_tree_exit_128_is_check_failed() -> None:
    # covers: merge-tree exit 128 -> `check failed`
    lines, counts = drift_check.check(["a"], _runner(merge={"a": (128, "")}))
    assert any(ln.startswith("check failed: a") for ln in lines)
    assert counts["failed"] == 1
    assert not lines[-1].startswith("Drift: none")


def test_fetch_failure_is_unknown() -> None:
    # covers: fetch failure -> `Drift: unknown — could not fetch origin`
    lines, _ = drift_check.check(["a"], _runner(fetch_rc=1))
    assert lines == ["Drift: unknown — could not fetch origin"]


def test_skill_md_has_no_merge_tree_and_names_script() -> None:
    # `grep -c 'merge-tree' SKILL.md` prints 0; epic_runner.py imports drift_check
    assert "merge-tree" not in SKILL_MD
    assert "import drift_check" in inspect.getsource(epic_runner)


def test_drift_section_removed_from_skill_md() -> None:
    # The section is gone from SKILL.md; the runner's finish runs the check
    assert "## Drift check against main" not in SKILL_MD
    assert "drift_check.check(" in inspect.getsource(epic_runner._summary_text)
