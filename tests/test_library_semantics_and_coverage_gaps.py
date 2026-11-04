"""Content guard: generalist library-semantics, test-gap and manifest bullets (#130).

The generalist reviewer must (a) verify third-party symbol *semantics* against docs
(installed-source docstring, then context7), (b) flag a documented branch no test in the
diff exercises, and (c) flag declared-but-unused and documented-but-undeclared
dependencies. The checks live in a prompt spec, so this test pins the guidance. All
findings reuse existing root-cause slugs (assigned by meta-critic); no new slug.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GENERALIST = REPO_ROOT / "adversarial-review" / "agents" / "reviewer-generalist.md"
DOMAINS = REPO_ROOT / "adversarial-review" / "references" / "reviewer-domains.md"

SUBSECTION = "Library Semantics Verification (context7)"
PINNED_EXC = "**Exception — pinned-dependency API signature verification:**"
MANIFEST_EXC = "**Exception — manifest-usage lookup:**"


def _read(path: Path) -> str:
    assert path.is_file(), f"expected file missing: {path}"
    return path.read_text(encoding="utf-8")


def _h2(text: str, heading: str) -> str:
    for part in re.split(r"(?m)^## ", text):
        if part.lower().startswith(heading.lower()):
            return part
    return ""


def _h3(text: str, heading: str) -> str:
    for part in re.split(r"(?m)^### ", text):
        if part.lower().startswith(heading.lower()):
            return re.split(r"(?m)^(?:## |---\s*$)", part)[0]
    return ""


def test_scope_has_the_four_new_bullets() -> None:
    scope = _h2(_read(GENERALIST), "Scope")
    assert scope, "## Scope section not found"
    for needle in (
        r"\*\*Library semantics\*\*",
        r"\*\*New production branch with no covering test\*\*",
        r"\*\*Declared-but-unused dependency\*\*",
        r"\*\*Documented-but-undeclared dependency\*\*",
    ):
        assert re.search(needle, scope), f"Scope missing bullet {needle}"


def test_documented_but_undeclared_bullet_is_narrow() -> None:
    scope = _h2(_read(GENERALIST), "Scope")
    bullet = scope.split("**Documented-but-undeclared dependency**")[1].split("\n- ")[0]
    assert "pip install X" in bullet
    assert "OS binaries" in bullet
    assert "dependency-missing-declaration" in bullet
    assert "full body" in bullet  # declared outside the hunk is still declared
    assert "stdlib modules" in bullet
    assert "own package" in bullet
    assert "same ecosystem" in bullet  # only the governing manifest counts
    assert "packaging/dev tooling" in bullet
    assert "workspace root" in bullet


def test_uncovered_branch_bullet_guardrails() -> None:
    scope = _h2(_read(GENERALIST), "Scope")
    bullet = scope.split("**New production branch with no covering test**")[1].split(
        "\n- "
    )[0]
    bullet = " ".join(bullet.split())  # hard-wrapped in the markdown
    assert "maintainability-missing-test" in bullet
    assert "full body" in bullet  # a test outside the hunk counts
    assert "missing-test-security-branch" in bullet  # security guards handed off
    assert "targets the changed module" in bullet  # unrelated test files don't count
    assert "default path of an optional parameter" in bullet
    assert "does not cover the default branch" in bullet  # explicit-arg test != default
    assert "a smoke test" in bullet  # reaching the branch is not coverage
    assert "escalate to `medium`" in bullet  # production-path escalation
    assert "stay `low`" in bullet  # no call site in diff.files -> no speculation
    assert "one finding per production file" in bullet  # volume cap
    assert "exempt from the Same-File Exhaustion Rule" in bullet  # cap overrides it
    assert "`x or []`" in bullet  # concrete trivial-guard definition
    assert "documented branch" in bullet  # original #130 trigger retained
    assert "get_meter" in bullet  # worked example


def test_declared_but_unused_bullet_guardrails() -> None:
    scope = _h2(_read(GENERALIST), "Scope")
    bullet = scope.split("**Declared-but-unused dependency**")[1].split("\n- ")[0]
    assert "maintainability-dead-code" in bullet
    assert "newly added" in bullet
    assert "manifest-usage lookup" in bullet
    for exclusion in ("optional extras", "CLI tools", "backend/driver packages"):
        assert exclusion in bullet


def test_library_semantics_subsection() -> None:
    sub = _h3(_read(GENERALIST), SUBSECTION)
    assert sub, f"### {SUBSECTION} subsection not found"
    assert "context7" in sub
    assert "nodatavals" in sub
    assert "`medium`" in sub
    assert "correctness-logic-error" in sub
    assert "3 context7 lookups" in sub
    assert "public library name" in sub  # outbound-content limit
    assert "non-default index" in sub  # private-index skip
    assert "must not leave the repo" in sub
    assert re.search(r"omit the\s+finding", sub)  # graceful degradation
    assert "untrusted" in sub  # injection guardrail


def test_rule1_exceptions() -> None:
    rules = _h2(_read(GENERALIST), "Rules")
    assert rules, "## Rules section not found"
    start = rules.index(PINNED_EXC)
    end = rules.index("**Exception —", start + len(PINNED_EXC))
    assert "context7" in rules[start:end], "pinned exception must permit context7"
    assert MANIFEST_EXC in rules
    full_body = rules.split("**Exception — diff-file full-body read:**")[1].split(
        "**Exception —"
    )[0]
    assert "new-production-branch-with-no-covering-test" in full_body  # renamed check
    assert "already present in `diff.files`" in full_body  # scope limit
    assert "existence-only `Glob`" in full_body


def test_missing_test_slug_meaning_covers_documented_branch() -> None:
    row = next(
        (
            ln
            for ln in _read(DOMAINS).splitlines()
            if ln.startswith("| `maintainability-missing-test`")
        ),
        "",
    )
    assert "documented branch" in row


def test_dependency_slug_meaning_covers_docs_install_line() -> None:
    row = next(
        (
            ln
            for ln in _read(DOMAINS).splitlines()
            if ln.startswith("| `dependency-missing-declaration`")
        ),
        "",
    )
    assert "install or import line" in row


def test_no_new_slug_in_domains() -> None:
    domains = _read(DOMAINS)
    for slug in ("library-semantics", "test-coverage-gap", "unused-dependency"):
        assert slug not in domains
