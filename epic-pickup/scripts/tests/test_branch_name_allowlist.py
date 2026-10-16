"""Guard for issue #498: epic-pickup must apply the ref-name allowlist right
after a node's branch is created, not only before ``mark-complete``.

``gh issue develop`` derives the branch name from the issue title, so a
non-ASCII title (e.g. ``→``) passes the ``<N>-*`` prefix check but fails the
allowlist. Caught only before ``mark-complete``, the node has already run and
opened its PR, and renaming the head branch then closes that PR. Step 5 must
check early and recreate the branch with an ASCII slug.

The static tests pin where the check sits in SKILL.md; the behavioral tests run
the slug pipeline and the ``EXISTING_BRANCH`` filter exactly as written in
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
    m = re.search(r"^\s*(EXISTING_BRANCH=.*)$", EARLY, re.MULTILINE)
    assert m, "EXISTING_BRANCH line missing from Step 5"
    return _sh(
        'LINKED="$(printf "%s\\n" "$@")"; '
        + m.group(1)
        + '; printf "%s\\n" "$EXISTING_BRANCH"',
        *branches,
        env={"PATH": os.environ["PATH"]},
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
    assert "grep -E" in block and "LC_ALL=C" in block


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


def test_pick_filter_prefers_first_allowlisted_branch() -> None:
    assert _pick(["455-kill-→-x", "455-kill-x", "455-other"]) == "455-kill-x\n"


def test_pick_filter_falls_back_to_first_when_none_valid() -> None:
    assert _pick(["455-a→", "455-b→"]) == "455-a→\n"


def test_pick_filter_empty_input_prints_nothing_meaningful() -> None:
    assert _pick([]).strip() == ""


# --- behavioral tests of the guard block itself (git repo + stubbed gh) ---

_BLOCK = re.search(
    r"^BAD=\"\$\(git branch --show-current\)\".*?"
    r"^echo \"Node #<N>: branch .*? ready off <base>\"$",
    EARLY,
    re.MULTILINE | re.DOTALL,
)
_GH_STUB = """#!/bin/bash
case "$1 $2" in
  "issue view") printf '%s\\n' "E2.6h — Kill table → finish" ;;
  "issue develop")
    [ -n "$GH_FAIL" ] && exit 1
    while [ $# -gt 0 ]; do [ "$1" = --name ] && name="$2"; shift; done
    git checkout -q -b "$name" ;;
esac
"""


def _run_guard(
    tmp_path: pathlib.Path,
    *,
    extra_commit: bool,
    base_ref: bool = True,
    branch: str = "455-kill-→-x",
    gh_fails: bool = False,
):
    assert _BLOCK, "guard block missing from Step 5"
    script = (
        _BLOCK.group(0)
        .replace("<N>", "455")
        .replace("<base>", "main")
        .replace("<github_repo>", "o/r")
        .replace("<M>", "0")
        .replace("<total>", "1")
        .replace("<epic>", "9")
        .replace("<remaining tickets, comma-separated>", "455")
    )
    # Hermetic: no ambient git config (commit signing, hooks) or inherited GIT_* vars.
    base_env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]

    def run(*a: str) -> None:
        subprocess.run(
            [*git, *a], cwd=tmp_path, env=base_env, check=True, capture_output=True
        )

    run("init", "-q", "-b", "main")
    run("commit", "-q", "--allow-empty", "-m", "base")
    if base_ref:
        run("update-ref", "refs/remotes/origin/main", "HEAD")
    run("checkout", "-q", "-b", branch)
    if extra_commit:
        run("commit", "-q", "--allow-empty", "-m", "work")
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text(_GH_STUB)
    gh.chmod(0o755)
    env = {**base_env, "PATH": f"{gh.parent}:{os.environ['PATH']}"}
    if gh_fails:
        env["GH_FAIL"] = "1"
    proc = subprocess.run(
        ["bash", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True
    )
    cur = subprocess.run(
        ["git", "branch", "--show-current"],
        cwd=tmp_path,
        env=base_env,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return proc, cur


def test_guard_recreates_fresh_bad_branch_with_ascii_name(tmp_path) -> None:
    proc, cur = _run_guard(tmp_path, extra_commit=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert ALLOWLIST.match(cur) and cur.startswith("455-") and "→" not in cur


def test_guard_halts_when_bad_branch_has_commits(tmp_path) -> None:
    proc, cur = _run_guard(tmp_path, extra_commit=True)
    assert proc.returncode == 1
    assert "already has commits" in proc.stdout and "Do not rename" in proc.stdout
    assert cur == "455-kill-→-x"  # not recreated or renamed


def test_guard_halts_when_commit_count_cannot_be_determined(tmp_path) -> None:
    proc, cur = _run_guard(tmp_path, extra_commit=False, base_ref=False)
    assert proc.returncode == 1 and "already has commits" in proc.stdout
    assert cur == "455-kill-→-x"


def test_guard_halts_when_recreate_fails(tmp_path) -> None:
    proc, cur = _run_guard(tmp_path, extra_commit=False, gh_fails=True)
    assert proc.returncode == 1 and "could not recreate" in proc.stdout
    assert "Do not rename" in proc.stdout
    assert cur == "455-kill-→-x"


def test_guard_leaves_valid_branch_alone(tmp_path) -> None:
    proc, cur = _run_guard(tmp_path, extra_commit=True, branch="455-ok-slug")
    assert proc.returncode == 0 and cur == "455-ok-slug"
    assert "ready off main" in proc.stdout
