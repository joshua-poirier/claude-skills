"""Guard for issue #498: epic-pickup must apply the ref-name allowlist right
after a node's branch is created, not only before ``mark-complete``.

``gh issue develop`` derives the branch name from the issue title, so a
non-ASCII title (e.g. ``→``) passes the ``<N>-*`` prefix check but fails the
allowlist. Caught only before ``mark-complete``, the node has already run and
opened its PR, and renaming the head branch then closes that PR. Step 5 must
check early and recreate the branch with an ASCII slug.

The static tests pin where the check sits in SKILL.md; the behavioral tests run
the slug pipeline and the ``EXISTING_BRANCH`` awk filter exactly as written in
SKILL.md (extracted, not copied) so a wrong snippet cannot pass on strings alone.
"""

import os
import pathlib
import re
import subprocess

SKILL_MD = (
    pathlib.Path(__file__).parent.parent.parent / "skills" / "epic-pickup" / "SKILL.md"
).read_text()

ALLOWLIST_RE = r"^[A-Za-z0-9_][A-Za-z0-9._/-]*$"
ALLOWLIST = re.compile(ALLOWLIST_RE)

STEP5 = SKILL_MD.index("## Step 5 — Loop over remaining nodes")
TICKET_PICKUP_CALL = SKILL_MD.index("Skill: ticket-pickup:ticket-pickup", STEP5)
EARLY = SKILL_MD[STEP5:TICKET_PICKUP_CALL]
LATE = SKILL_MD[TICKET_PICKUP_CALL:]


def _sh(script: str, *args: str, env: dict[str, str] | None = None) -> str:
    return subprocess.run(
        ["bash", "-c", script, "_", *args],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    ).stdout


def _slug(title: str) -> str:
    line = re.search(r"^\s*(SLUG=.*)$", EARLY, re.MULTILINE)
    assert line, "SLUG= line missing from Step 5"
    return _sh(f'TITLE="$1"; {line.group(1)}; printf %s "$SLUG"', title)


def _pick(branches: list[str]) -> str:
    m = re.search(r"LC_ALL=C awk '([^']*ok[^']*)'", EARLY)
    assert m, "EXISTING_BRANCH awk filter missing from Step 5"
    return _sh(
        'printf "%s\\n" "$@" | LC_ALL=C awk "$AWK"',
        *branches,
        env={"PATH": os.environ["PATH"], "AWK": m.group(1)},
    )


def test_allowlist_runs_before_ticket_pickup_and_stays_as_late_backstop() -> None:
    assert ALLOWLIST_RE in EARLY, "allowlist must run before ticket-pickup is invoked"
    assert ALLOWLIST_RE in LATE, "late pre-mark-complete check must stay as a backstop"


def test_recreate_uses_explicit_ascii_name_and_c_locale() -> None:
    assert re.search(r"gh issue develop .*--name \"\$NAME\"", EARLY)
    assert "LC_ALL=C" in EARLY


def test_halt_message_says_renaming_closes_the_pr() -> None:
    text = " ".join(EARLY.replace("**", "").lower().split())
    assert "renaming a pr's head branch closes the pr" in text


def test_existing_branch_lookup_filters_by_allowlist() -> None:
    block = EARLY[EARLY.index("EXISTING_BRANCH=") :].splitlines()[0]
    assert "awk" in block and "LC_ALL=C" in block


def test_slug_of_non_ascii_title_is_allowlist_valid() -> None:
    title = "E2.6h — Kill table during upload: audit the run → finish window …"
    slug = _slug(title)
    assert slug == "e2-6h-kill-table-during-upload-audit-the-run-finish-window"[
        :50
    ].rstrip("-")
    assert ALLOWLIST.match(f"455-{slug}")


def test_slug_falls_back_when_title_has_no_ascii_alphanumerics() -> None:
    assert _slug("→→→ …") == ""  # caller does NAME="<N>-${SLUG:-node}"
    assert _slug("") == ""
    assert 'NAME="<N>-${SLUG:-node}"' in EARLY


def test_slug_truncates_without_trailing_hyphen() -> None:
    slug = _slug("word " * 30)
    assert len(slug) <= 50
    assert not slug.endswith("-") and not slug.startswith("-")


def test_awk_filter_prefers_first_allowlisted_branch() -> None:
    assert _pick(["455-kill-→-x", "455-kill-x", "455-other"]) == "455-kill-x\n"


def test_awk_filter_falls_back_to_first_when_none_valid() -> None:
    assert _pick(["455-a→", "455-b→"]) == "455-a→\n"


def test_awk_filter_empty_input_prints_nothing_meaningful() -> None:
    assert _pick([]).strip() == ""
